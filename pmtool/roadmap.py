"""The roadmap ("Plan future sprints"; tables ``roadmaps``,
``roadmap_messages``, ``roadmap_items``, migration v16). The contract the
board view, the product owner run and the PM's hand-off code against is
``docs/roadmap.md``; this docstring is the short version.

One roadmap per project: the user's **vision** (free text), a **dialogue**
between you and the product owner run (messages of kind ``text``,
``questions`` and ``answers``: the request thread's kinds and shapes,
checked by :func:`pmtool.assistant.clean_questions` and
:func:`pmtool.assistant.clean_answers`), and **items**: proposed future
sprint goals in order (``position`` 1..N), each ``{title, goal,
rationale}``, who proposed it (``you`` or ``owner``) and its ``state``::

    add -> proposed --approve--> approved --planned--> planned
           proposed <-unapprove- approved <--unplan-- planned
                                  (unplan: its sprint was deleted)
    proposed|approved --remove--> removed --restore--> proposed (last)

Removed items are kept (position 0, shown as None) so the dialogue still
makes sense and the owner can see what was turned down. ``planned`` keeps
the sprint's name (``sprint``), as a goal request's plan does.

Who may do what comes from who the caller is (:func:`caller`, like
:mod:`pmtool.kb_review`), never from a flag: :data:`ALLOWED`. ``you``
(the user: no agent marker, or the board) may do everything but say as
the owner or ask; ``owner`` (the product owner run, :data:`ENV`) may
say, ask, add items and update proposed ones; ``pm`` (the PM session)
may only acknowledge approved items (:func:`ack`) and mark them planned.
Every other agent reads only.

Text is masked like task text (:mod:`pmtool.text_mask`): an agent's
always, the user's stored as typed (the CLI warns, the board checks
before saving); event data always. Events: ``roadmap_vision``,
``roadmap_message``, ``roadmap_item`` (``action``). Standard library
only.
"""

import json
import os
from datetime import timedelta

from pmtool import db, hosts, sprint_text  # text_mask: where it is used
from pmtool.storage import (MAX_BODY, check_id, clean_body, clean_name,
                            preview, require_project)

ENV = hosts.ROADMAP_ENV        # PM_ROADMAP=<project>: the owner run

YOU, OWNER, PM, AGENT = "you", "owner", "pm", "agent"
AUTHORS = (YOU, OWNER)         # who writes messages and proposes items
STATES = ("proposed", "approved", "planned", "removed")
KINDS = ("text", "questions", "answers")
ACTIONS = ("add", "update", "move", "remove", "restore", "approve",
           "unapprove", "planned", "unplan", "ack")
# ``pm task add --roadmap ID`` records ``source: "roadmap:<id>"`` in the
# task's task_add event (as ``--request N`` records ``request:<id>``):
# the task's link back to its goal, with no new column.
SOURCE = "roadmap:"

TITLE_MAX, GOAL_MAX, RATIONALE_MAX = 120, 2000, 2000
NOTE_MAX = 500                 # the PM's note on an acknowledgement
MAX_ITEMS = 50                 # items not removed, per project

# action -> who may do it (``caller()["as"]``); docs/roadmap.md has the
# table.
ALLOWED = {
    "show": (YOU, OWNER, PM, AGENT),
    "vision": (YOU,),
    "say": (YOU, OWNER),
    "ask": (OWNER,),
    "answer": (YOU,),
    "add": (YOU, OWNER),
    "update": (YOU, OWNER),
    "move": (YOU,),
    "remove": (YOU,),
    "restore": (YOU,),
    "approve": (YOU,),
    "unapprove": (YOU,),
    "planned": (PM, YOU),
    "ack": (PM,),
}
COMMANDS = {"vision": "pm roadmap vision", "say": "pm roadmap say",
            "ask": "pm roadmap ask", "answer": "pm roadmap answer",
            "add": "pm roadmap item add", "update": "pm roadmap item update",
            "move": "pm roadmap item move",
            "remove": "pm roadmap item remove",
            "restore": "pm roadmap item restore",
            "approve": "pm roadmap approve",
            "unapprove": "pm roadmap unapprove",
            "planned": "pm roadmap planned", "ack": "pm roadmap ack"}
_WHO = {YOU: "you", OWNER: "the product owner run", PM: "the PM"}
_USER_DOES = ("the user does this on the board's Roadmap view, or with %s "
              "in a terminal")
_HINT = {
    "approve": "only the user approves a goal: " + _USER_DOES,
    "unapprove": "only the user takes an approval back: " + _USER_DOES,
    "remove": "only the user removes a goal: " + _USER_DOES,
    "restore": _USER_DOES,
    "move": "only the user orders the goals: " + _USER_DOES,
    "vision": "the vision is the user's own words: " + _USER_DOES,
    "answer": "the answers are the user's: " + _USER_DOES,
    "ask": "only the product owner run asks the user questions",
    "planned": "the PM marks an approved goal planned once it filed the "
               "sprint and its tasks",
    "ack": "the PM acknowledges an approved goal it will plan, so it stops "
           "waking for it",
}


class Refused(ValueError):
    """This caller may not do this (exit 2 in the CLI, 403 on the
    board)."""


# ---------------------------------------------------------------- who

def caller(conn, project, environ=None):
    """Who this process is for the roadmap: ``{"as": you|owner|pm|agent,
    "who": a plain label, "project": the owner run's project or None}``.

    :func:`pmtool.hosts.detect`: the user (no agent marker) is ``you``; a
    host session is ``pm`` when it holds the project's PM role, or when
    hosts are off (a test or temp database: every host session counts as
    the PM, as for the PM-only commands); a host's sub-agent, a host
    session that isn't the PM, a squad lead, a worker run and the
    request assistant are ``agent`` (read only).

    ``PM_ROADMAP`` (:data:`ENV`) can only narrow what is allowed, never
    widen it: it makes the owner run of a process pm started for it
    (``hosts.detect`` says ``owner``) and of the user's own process (no
    agent marker); anyone else that sets it (the PM, a worker, the
    assistant, a sub-agent, a process that also has the Insights
    analyst's ``PM_INSIGHTS``) reads only, as ``agent``."""
    env = os.environ if environ is None else environ
    mark = (env.get(ENV) or "").strip()
    actor = hosts.detect(env)
    if (mark and actor["role"] in ("user", "owner")
            and not (env.get(hosts.INSIGHTS_ENV) or "").strip()):
        return {"as": OWNER, "who": _WHO[OWNER], "project": mark}
    c = _unmarked(conn, project, env, actor)
    if mark:
        return {"as": AGENT, "project": None,
                "who": "%s with %s set (it only narrows)" % (c["who"], ENV)}
    return c


def _unmarked(conn, project, env, actor):
    """:func:`caller` as if ``PM_ROADMAP`` weren't set."""
    role = actor["role"]
    if role == "user":
        return {"as": YOU, "who": "you", "project": None}
    if role == "host":
        actor = hosts.resolve(conn, project, actor)
        if actor["role"] == "subagent":
            return {"as": AGENT, "project": None,
                    "who": "a sub-agent of %s" % hosts.label(
                        actor["parent"]["host"], actor["parent"]["session"])}
        if not hosts.active(env):
            return {"as": PM, "who": _WHO[PM], "project": None}
        me = hosts.whoami(hosts.get_role(conn, project), actor)
        if me["is_pm"]:
            return {"as": PM, "who": _WHO[PM], "project": None}
        return {"as": AGENT, "project": None,
                "who": "a %s session that isn't the PM of %s"
                       % (hosts.LABELS.get(actor["host"], "host"), project)}
    return {"as": AGENT, "project": None,
            "who": {"lead": "a squad lead", "worker": "a pm worker run",
                    "assistant": "the request assistant",
                    "owner": _WHO[OWNER]}.get(role, "an agent")}


def board_caller():
    """The board writes as the user."""
    return {"as": YOU, "who": "you", "project": None}


def check(c, project, action):
    """``c["as"]`` (raise :class:`Refused` unless ``c`` may do
    ``action``)."""
    who = c["as"]
    if who == OWNER and c.get("project") not in (None, project):
        raise Refused("this product owner run is for project %r (%s), not "
                      "%r" % (c["project"], ENV, project))
    if who in ALLOWED[action]:
        return who
    allowed = " or ".join(_WHO[x] for x in ALLOWED[action])
    hint = _HINT.get(action)
    if hint is None and who == PM:
        hint = ("the PM doesn't propose goals: it plans the ones the user "
                "approved (pm roadmap planned)")
    if hint is None:
        hint = "it may read the roadmap with pm roadmap show"
    if "%s" in hint:
        hint = hint % COMMANDS[action]
    raise Refused("`%s` is for %s, and this is %s: %s"
                  % (COMMANDS[action], allowed, c["who"], hint))


def _by(by, action):
    """``by`` checked against :data:`ALLOWED` (the store's own guard, for
    callers that pass ``by`` directly)."""
    if by not in ALLOWED[action] or by == AGENT:
        raise Refused("%s may not %s on the roadmap" % (
            _WHO.get(by, repr(by)), action))
    return by


# ---------------------------------------------------------------- reads

def _ensure(conn, project, ts):
    conn.execute("INSERT OR IGNORE INTO roadmaps (project, created, updated)"
                 " VALUES (?, ?, ?)", (project, ts, ts))
    conn.execute("UPDATE roadmaps SET updated = ? WHERE project = ?",
                 (ts, project))


def _message(row):
    d = dict(row)
    d.pop("project", None)
    d["data"] = None
    if d["kind"] != "text":
        try:
            d["data"] = json.loads(d["body"])
        except ValueError:
            d["data"] = None
    return {k: d[k] for k in ("id", "author", "kind", "body", "data",
                              "created")}


def list_messages(conn, project):
    """The dialogue, oldest first."""
    return [_message(r) for r in conn.execute(
        "SELECT * FROM roadmap_messages WHERE project = ? ORDER BY id",
        (project,)).fetchall()]


def linked_tasks(conn, project, iid=None):
    """``{item id: [slug, ...]}``: the tasks still there that were filed
    for a roadmap item (``pm task add --roadmap ID``: the latest task_add
    event of the task has ``source: "roadmap:<id>"``), in filing order."""
    q = ("SELECT json_extract(e.data, '$.source'), t.slug FROM events e"
         " JOIN tasks t ON t.id = e.task_id WHERE e.project = ? AND"
         " e.kind = 'task_add' AND e.id = (SELECT MAX(id) FROM events"
         " WHERE kind = 'task_add' AND task_id = t.id) AND ")
    if iid is None:
        q, args = q + "json_extract(e.data, '$.source') LIKE ?", \
            (project, SOURCE + "%")
    else:
        q, args = q + "json_extract(e.data, '$.source') = ?", \
            (project, SOURCE + str(int(iid)))
    out = {}
    for src, slug in conn.execute(q + " ORDER BY e.id", args):
        n = src[len(SOURCE):]
        if n.isdigit() and slug not in out.setdefault(int(n), []):
            out[int(n)].append(slug)
    return out


# An acknowledged goal still not planned this long after the PM's
# acknowledgement waits on the PM again (docs/roadmap.md, section 14), so an
# acknowledgement can't hide a goal for long.
ACK_FRESH_MINUTES = 120


def pm_acks(conn, project, iid=None):
    """``{item id: {"ack": {at, note} or None, "since": ts}}`` from the
    ``roadmap_item`` events, oldest first (docs/roadmap.md, section 14; no
    column). ``ack`` and ``planned`` acknowledge (``planned`` drops an
    earlier note), and so does an ``unplan`` by the PM (it deleted the
    sprint itself). ``approve``, ``update`` (the user changed the goal) and
    an ``unplan`` by the user (it deleted the sprint, on the board or at a
    terminal) take
    the acknowledgement back; ``since`` is when that happened."""
    q = ("SELECT ts, data FROM events WHERE project = ? AND kind ="
         " 'roadmap_item' AND json_extract(data, '$.action') IN ('ack',"
         " 'planned', 'approve', 'update', 'unplan')"
         # pm roadmap ack --order is about the order, not a goal.
         " AND json_extract(data, '$.order') IS NULL")
    args = [project]
    if iid is not None:
        q += " AND json_extract(data, '$.item') = ?"
        args.append(int(iid))
    out = {}
    for ts, raw in conn.execute(q + " ORDER BY id", args):
        try:
            d = json.loads(raw)
            n = int(d["item"])
        except (TypeError, ValueError, KeyError):
            continue
        a = d.get("action")
        cur = out.setdefault(n, {"ack": None, "since": ts})
        if a == "ack":
            cur["ack"] = {"at": ts, "note": d.get("note") or ""}
        elif a == "planned" or (a == "unplan" and d.get("by") == PM):
            cur["ack"] = {"at": ts, "note": ""}  # an earlier note is done
        else:
            cur["ack"], cur["since"] = None, ts
    return out


def waiting_since(mark, approved_at, now=None):
    """When an approved goal started waiting on the PM (``mark``: its
    :func:`pm_acks` entry), or None while a fresh acknowledgement holds:
    with no acknowledgement, since it was approved (or changed); with one
    older than :data:`ACK_FRESH_MINUTES`, since it went stale."""
    ack = (mark or {}).get("ack")
    if ack is None:
        return (mark or {}).get("since") or approved_at
    at = db._parse_now_ts(ack["at"])
    if at is None:
        return None
    stale = at + timedelta(minutes=ACK_FRESH_MINUTES)
    now = db._parse_now_ts(now or db.now())
    if now is None or now < stale:
        return None
    return stale.strftime("%Y-%m-%dT%H:%M:%SZ")


def _task_count(conn, project, slugs):
    """How many of ``slugs`` count (:func:`db.count_tasks`): a task done as
    a duplicate is listed in ``tasks`` but not counted, as everywhere."""
    if not slugs:
        return 0
    return db.count_tasks(t for t in (db.get_task(conn, project, s)
                                      for s in slugs) if t)["total"]


def _item(conn, row, tasks=None, acks=None, shared=None):
    d = dict(row)
    d.pop("project", None)
    if d["state"] == "removed" or not d["position"]:
        d["position"] = None
    d["sprint_status"] = None
    if d["sprint"]:
        s = db.get_sprint(conn, row["project"], d["sprint"])
        d["sprint_status"] = s["status"] if s else None
    if tasks is None:
        tasks = linked_tasks(conn, row["project"], row["id"])
    d["tasks"] = list(tasks.get(row["id"], ()))
    d["task_count"] = _task_count(conn, row["project"], d["tasks"])
    # What the card counts: with one goal per sprint, the sprint's tasks
    # too, each once (pmtool/roadmap_one_goal.py).
    from pmtool import roadmap_one_goal
    d["progress"] = roadmap_one_goal.progress(conn, row["project"], d, shared)
    d["pm_ack"] = d["pm_waiting"] = None
    if d["state"] == "approved":
        if acks is None:
            acks = pm_acks(conn, row["project"], row["id"])
        mark = acks.get(row["id"])
        d["pm_ack"] = (mark or {}).get("ack")
        since = waiting_since(mark, d["approved_at"])
        d["pm_waiting"] = {"since": since} if since else None
    keys = ("id", "position", "title", "goal", "rationale", "proposed_by",
            "edited_by", "state", "sprint", "sprint_status", "tasks",
            "task_count", "progress", "pm_ack", "pm_waiting", "approved_at",
            "planned_at", "created", "updated")
    return {k: d[k] for k in keys}


def list_items(conn, project, states=None):
    """Items in order: the ones not removed by position, then the removed
    ones by id. ``states`` filters."""
    rows = conn.execute(
        "SELECT * FROM roadmap_items WHERE project = ? ORDER BY"
        " state = 'removed', CASE WHEN state = 'removed' THEN 0 ELSE"
        " position END, id", (project,)).fetchall()
    linked = linked_tasks(conn, project) if rows else {}
    acks = pm_acks(conn, project) if any(
        r["state"] == "approved" for r in rows) else {}
    from pmtool import roadmap_one_goal
    shared = roadmap_one_goal.sharers(conn, project) if rows else {}
    out = [_item(conn, r, linked, acks, shared) for r in rows]
    if states is not None:
        out = [i for i in out if i["state"] in states]
    return out


def approved_items(conn, project):
    """The approved items, in order: what the PM has to plan."""
    return list_items(conn, project, states=("approved",))


def item_id(text):
    """An item id from ``3`` or ``#3``."""
    try:
        n = int(str(text).strip().lstrip("#"))
    except ValueError:
        raise ValueError("invalid roadmap item id %r" % (text,)) from None
    return check_id("roadmap item id", n)


def get_item(conn, project, iid):
    """One item, or KeyError."""
    iid = item_id(iid)
    row = conn.execute("SELECT * FROM roadmap_items WHERE id = ? AND"
                       " project = ?", (iid, project)).fetchone()
    if row is None:
        raise KeyError("no roadmap item #%d in project %r" % (iid, project))
    return _item(conn, row)


def pending_questions(msgs):
    """``{message, round, questions}`` of the owner's latest questions
    when no message of yours came after them, else None."""
    rounds = 0
    pending = None
    for m in msgs:
        if m["kind"] == "questions":
            rounds += 1
            pending = {"message": m["id"], "round": rounds,
                       "questions": (m["data"] or {}).get("questions", [])}
        elif m["author"] == YOU:
            pending = None
    return pending


def view(conn, project):
    """The whole roadmap: ``{project, vision, vision_updated, messages,
    questions, items, counts, pm_order, shared_sprints, created, updated}``
    (docs/roadmap.md, "The roadmap")."""
    require_project(conn, project)
    with db.read_tx(conn):
        row = conn.execute("SELECT * FROM roadmaps WHERE project = ?",
                           (project,)).fetchone()
        msgs = list_messages(conn, project)
        items = list_items(conn, project)
        from pmtool import roadmap_order_pm  # section 16: has the PM seen
        pm_order = roadmap_order_pm.state(conn, project)  # the new order?
        from pmtool import roadmap_one_goal  # section 17: old rows only
        shared = roadmap_one_goal.shared_sprints(conn, project)
    counts = {s: sum(1 for i in items if i["state"] == s) for s in STATES}
    return {"project": project,
            "vision": row["vision"] if row else "",
            "vision_updated": row["vision_updated"] if row else None,
            "messages": msgs,
            "questions": pending_questions(msgs),
            "items": items,
            "counts": counts,
            "pm_order": pm_order,
            "shared_sprints": shared,
            "created": row["created"] if row else None,
            "updated": row["updated"] if row else None}


# ---------------------------------------------------------------- writes

def _writer(by, writer):
    """The owner's and the PM's text is an agent's, whatever was passed."""
    from pmtool import text_mask
    return writer if by == YOU else text_mask.AGENT


@db.atomic
def set_vision(conn, project, text, by=YOU, writer=None):
    """Replace the vision (``""`` clears it); returns :func:`view`. No
    change: no event."""
    from pmtool import text_mask
    _by(by, "vision")
    require_project(conn, project)
    text = text_mask.prepare(conn, _writer(by, writer), clean_body(
        "vision", text if text is not None else "", MAX_BODY,
        allow_empty=True))
    row = conn.execute("SELECT vision FROM roadmaps WHERE project = ?",
                       (project,)).fetchone()
    if (row["vision"] if row else "") != text:
        ts = db.now()
        _ensure(conn, project, ts)
        conn.execute("UPDATE roadmaps SET vision = ?, vision_updated = ?"
                     " WHERE project = ?", (text, ts, project))
        db._log(conn, project, "roadmap_vision", None,
                {"by": by, "chars": len(text), "preview": preview(text)})
    return view(conn, project)


def _plain(kind, body):
    """A message as one line of words, for its event's preview."""
    if kind == "text":
        return body
    d = json.loads(body)
    if kind == "questions":
        return "; ".join(q["question"] for q in d["questions"])
    return "; ".join("%s: %s" % (a["header"], ", ".join(
        a["selected"] + ([a["other"]] if a["other"] else [])))
        for a in d["answers"])


def _add_message(conn, project, author, kind, body, extra=None):
    ts = db.now()
    _ensure(conn, project, ts)
    cur = conn.execute("INSERT INTO roadmap_messages (project, author, kind,"
                       " body, created) VALUES (?, ?, ?, ?, ?)",
                       (project, author, kind, body, ts))
    data = {"message": cur.lastrowid, "author": author, "kind": kind,
            "preview": preview(_plain(kind, body))}
    data.update(extra or {})
    db._log(conn, project, "roadmap_message", None, data)
    return _message(conn.execute("SELECT * FROM roadmap_messages WHERE"
                                 " id = ?", (cur.lastrowid,)).fetchone())


@db.atomic
def say(conn, project, text, by=YOU, writer=None):
    """A text message in the dialogue from ``by`` (``you`` or
    ``owner``); returns the message."""
    from pmtool import text_mask
    _by(by, "say")
    require_project(conn, project)
    body = text_mask.prepare(conn, _writer(by, writer),
                             clean_body("message", text, MAX_BODY))
    return _add_message(conn, project, by, "text", body)


def _dump(data):
    return json.dumps(data, ensure_ascii=False)


@db.atomic
def ask(conn, project, data, by=OWNER):
    """The owner's multiple-choice questions (the request assistant's
    schema: :func:`pmtool.assistant.clean_questions`). Refused while an
    earlier round still waits on your answers. Returns the message."""
    from pmtool import text_mask
    from pmtool import assistant
    _by(by, "ask")
    require_project(conn, project)
    q = assistant.clean_questions(data)
    msgs = list_messages(conn, project)
    pending = pending_questions(msgs)
    if pending:
        raise ValueError("round %d of questions still waits on the user's "
                         "answers: say more with pm roadmap say, or end "
                         "your turn" % pending["round"])
    n = sum(1 for m in msgs if m["kind"] == "questions") + 1
    body = text_mask.prepare_json(conn, text_mask.AGENT, _dump(
        {"kind": "questions", "round": n, "questions": q["questions"]}))
    return _add_message(conn, project, OWNER, "questions", body,
                        {"round": n})


@db.atomic
def answer(conn, project, answers, by=YOU, writer=None):
    """Your answers to the pending questions (``{answers: [{selected,
    other}]}`` or the list; :func:`pmtool.assistant.clean_answers`).
    Returns the message."""
    from pmtool import text_mask
    from pmtool import assistant
    _by(by, "answer")
    require_project(conn, project)
    pending = pending_questions(list_messages(conn, project))
    if pending is None:
        raise ValueError("no questions are waiting on an answer")
    if isinstance(answers, dict):
        answers = answers.get("answers")
    if not isinstance(answers, list):
        raise ValueError('expected {"answers": [{"selected": [...], '
                         '"other": "..."}]}, one per question')
    clean = assistant.clean_answers(pending["questions"], answers)
    body = text_mask.prepare_json(conn, _writer(by, writer), _dump(
        {"kind": "answers", "round": pending["round"], "answers": clean}))
    return _add_message(conn, project, YOU, "answers", body,
                        {"round": pending["round"]})


def _clean_fields(fields, need_title):
    out = {}
    if "title" in fields or need_title:
        out["title"] = clean_name("title", fields.get("title"), TITLE_MAX)
    for k, n in (("goal", GOAL_MAX), ("rationale", RATIONALE_MAX)):
        if k in fields:
            v = fields[k]
            out[k] = clean_body(k, "" if v is None else v, n,
                                allow_empty=True)
    unknown = set(fields) - {"title", "goal", "rationale"}
    if unknown:
        raise ValueError("unknown roadmap item field(s): %s (use title, "
                         "goal, rationale)" % ", ".join(sorted(unknown)))
    return out


def _active_ids(conn, project):
    return [r[0] for r in conn.execute(
        "SELECT id FROM roadmap_items WHERE project = ? AND state <>"
        " 'removed' ORDER BY position, id", (project,)).fetchall()]


def _renumber(conn, ids, ts):
    for i, iid in enumerate(ids, 1):
        conn.execute("UPDATE roadmap_items SET position = ?, updated = ?"
                     " WHERE id = ? AND position <> ?", (i, ts, iid, i))


def _log_item(conn, project, action, item, by, extra=None):
    data = {"action": action, "item": item["id"], "title": item["title"],
            "state": item["state"], "by": by}
    data.update(extra or {})
    return db._log(conn, project, "roadmap_item", None, data)


def _at(at, n):
    if at is None:
        return n + 1
    if isinstance(at, bool) or not isinstance(at, int):
        raise ValueError("at must be a position number")
    return max(1, min(at, n + 1))


@db.atomic
def add_item(conn, project, title, goal="", rationale="", by=YOU,
             writer=None, at=None):
    """A proposed item (last, or at position ``at``); returns it."""
    from pmtool import text_mask
    _by(by, "add")
    require_project(conn, project)
    f = text_mask.prepare_fields(
        conn, _writer(by, writer), _clean_fields(
            {"title": title, "goal": goal, "rationale": rationale}, True),
        ("title", "goal", "rationale"))
    ids = _active_ids(conn, project)
    if len(ids) >= MAX_ITEMS:
        raise ValueError("a roadmap holds at most %d goals (removed ones "
                         "don't count): remove one first" % MAX_ITEMS)
    pos = _at(at, len(ids))
    ts = db.now()
    _ensure(conn, project, ts)
    cur = conn.execute(
        "INSERT INTO roadmap_items (project, position, title, goal,"
        " rationale, proposed_by, created, updated) VALUES"
        " (?, ?, ?, ?, ?, ?, ?, ?)",
        (project, pos, f["title"], f["goal"], f["rationale"], by, ts, ts))
    ids.insert(pos - 1, cur.lastrowid)
    _renumber(conn, ids, ts)
    item = get_item(conn, project, cur.lastrowid)
    _log_item(conn, project, "add", item, by,
              {"position": item["position"]})
    return item


def _state_error(item, action):
    iid, st = item["id"], item["state"]
    if st == "planned" and action == "unapprove":
        from pmtool.sprint_label import sprint_label
        return ValueError(
            "roadmap item #%d is already planned as %s, so it can't be "
            "unapproved: the PM has filed its sprint and tasks. To take it "
            "back, the PM drops or moves the sprint's tasks and deletes the "
            "sprint (pm sprint delete %s), which puts the goal back to "
            "approved; then unapprove it" % (
                iid, sprint_label(item["sprint"], lower=True),
                sprint_text.named(item["sprint"])))
    if st == "planned":
        from pmtool.sprint_label import sprint_label
        return ValueError("roadmap item #%d is already planned as %s, so "
                          "it can't be %s" % (
                              iid, sprint_label(item["sprint"], lower=True), {
                                  "update": "changed", "remove": "removed",
                                  "unapprove": "unapproved",
                                  "approve": "approved again",
                                  "planned": "planned again",
                                  "move": "moved"}.get(action, action)))
    if st == "removed":
        return ValueError("roadmap item #%d was removed: restore it first "
                          "(pm roadmap item restore %d)" % (iid, iid))
    return ValueError("roadmap item #%d is %s" % (iid, st))


@db.atomic
def update_item(conn, project, iid, by=YOU, writer=None, **fields):
    """Change an item's title, goal or rationale. You: a proposed or
    approved item (it stays approved); the owner: a proposed one only.
    No change: no event. Returns the item."""
    from pmtool import text_mask
    _by(by, "update")
    item = get_item(conn, project, iid)
    if item["state"] in ("planned", "removed"):
        raise _state_error(item, "update")
    if by == OWNER and item["state"] != "proposed":
        raise Refused("roadmap item #%d is approved: only the user changes "
                      "an approved goal (propose a new one instead, or say "
                      "why in the dialogue)" % item["id"])
    f = text_mask.prepare_fields(conn, _writer(by, writer),
                                 _clean_fields(fields, False),
                                 ("title", "goal", "rationale"))
    changed = [k for k in ("title", "goal", "rationale")
               if k in f and f[k] != item[k]]
    if not changed:
        return item
    ts = db.now()
    _ensure(conn, project, ts)
    conn.execute("UPDATE roadmap_items SET %s, edited_by = ?, updated = ?"
                 " WHERE id = ?" % ", ".join("%s = ?" % k for k in changed),
                 [f[k] for k in changed] + [by, ts, item["id"]])
    item = get_item(conn, project, item["id"])
    _log_item(conn, project, "update", item, by, {"fields": changed})
    return item


@db.atomic
def move_item(conn, project, iid, to=None, by_step=None, by=YOU, **where):
    """Move a goal that has not started to position ``to`` (clamped),
    ``by_step`` places (-1 up, 1 down), or ``top=True``,
    ``before=ID``, ``after=ID``; a planned goal's sprint moves with it
    (:func:`pmtool.roadmap_order.move`, docs/roadmap.md section 15).
    Returns the item."""
    from pmtool import roadmap_order
    return roadmap_order.move(conn, project, iid, to=to, by_step=by_step,
                              by=by, **where)["item"]


def _set_state(conn, project, item, state, action, by, extra=None,
               **cols):
    ts = db.now()
    _ensure(conn, project, ts)
    sets = dict(cols, state=state, updated=ts)
    # Conditional on the state read: a second writer that got there first
    # makes this one fail rather than write over it.
    cur = conn.execute(
        "UPDATE roadmap_items SET %s WHERE id = ? AND state = ?"
        % ", ".join("%s = ?" % k for k in sets),
        list(sets.values()) + [item["id"], item["state"]])
    if cur.rowcount != 1:
        raise db.Conflict("roadmap item #%d changed meanwhile; read it again"
                          % item["id"])
    old = item["state"]
    item = get_item(conn, project, item["id"])
    _log_item(conn, project, action, item, by, dict({"from": old},
                                                    **(extra or {})))
    return item


@db.atomic
def remove_item(conn, project, iid, by=YOU):
    """Remove a proposed or approved item (kept, state ``removed``; the
    rest move up). Returns it."""
    _by(by, "remove")
    item = get_item(conn, project, iid)
    if item["state"] not in ("proposed", "approved"):
        raise _state_error(item, "remove")
    item = _set_state(conn, project, item, "removed", "remove", by,
                      position=0, approved_at=None)
    _renumber(conn, _active_ids(conn, project), db.now())
    return item


@db.atomic
def restore_item(conn, project, iid, by=YOU):
    """A removed item back as proposed, last. Returns it."""
    _by(by, "restore")
    item = get_item(conn, project, iid)
    if item["state"] != "removed":
        raise ValueError("roadmap item #%d isn't removed (it is %s)"
                         % (item["id"], item["state"]))
    ids = _active_ids(conn, project)
    if len(ids) >= MAX_ITEMS:
        raise ValueError("a roadmap holds at most %d goals: remove one "
                         "first" % MAX_ITEMS)
    return _set_state(conn, project, item, "proposed", "restore", by,
                      {"position": len(ids) + 1}, position=len(ids) + 1)


def _many(conn, project, ids):
    if isinstance(ids, (str, int)):
        ids = [ids]
    out = []
    for i in ids:
        it = get_item(conn, project, i)
        if it["id"] not in [x["id"] for x in out]:
            out.append(it)
    if not out:
        raise ValueError("name at least one roadmap item")
    return out


@db.atomic
def approve(conn, project, ids, by=YOU):
    """Approve items (proposed -> approved; already approved: unchanged,
    no event). All or none: one that is planned or removed refuses the
    lot. Returns the items."""
    _by(by, "approve")
    items = _many(conn, project, ids)
    for it in items:
        if it["state"] not in ("proposed", "approved"):
            raise _state_error(it, "approve")
    ts = db.now()
    return [_set_state(conn, project, it, "approved", "approve", by,
                       approved_at=ts) if it["state"] == "proposed" else it
            for it in items]


@db.atomic
def unapprove(conn, project, ids, by=YOU):
    """Take approvals back (approved -> proposed; proposed: unchanged).
    A planned item refuses the lot. Returns the items."""
    _by(by, "unapprove")
    items = _many(conn, project, ids)
    for it in items:
        if it["state"] not in ("proposed", "approved"):
            raise _state_error(it, "unapprove")
    return [_set_state(conn, project, it, "proposed", "unapprove", by,
                       approved_at=None) if it["state"] == "approved"
            else it for it in items]


@db.atomic
def mark_planned(conn, project, iid, sprint, by=PM):
    """An approved item became sprint ``sprint`` (it must exist and not be
    closed): state ``planned``, the sprint's name kept. The same sprint
    again: unchanged. Returns the item."""
    _by(by, "planned")
    item = get_item(conn, project, iid)
    name = db._clean_sprint_name(sprint)
    if item["state"] == "planned" and item["sprint"] == name:
        return item
    if item["state"] != "approved":
        if item["state"] == "proposed":
            raise ValueError(
                "roadmap item #%d is proposed, not approved: only goals the "
                "user approved are planned (they approve it on the board's "
                "Roadmap view or with pm roadmap approve %d)"
                % (item["id"], item["id"]))
        raise _state_error(item, "planned")
    s = db.get_sprint(conn, project, name)
    if s is None:
        raise KeyError("no sprint %s in project %r: add it first with pm "
                       "sprint add %s --goal ..."
                       % (sprint_text.named(name), project,
                          sprint_text.named(name)))
    if s["status"] == "closed":
        raise ValueError("sprint %s is closed: plan the goal into an open "
                         "sprint" % sprint_text.named(s["name"]))
    from pmtool import roadmap_one_goal  # one roadmap goal per sprint
    roadmap_one_goal.refuse_second(conn, project, item["id"], s["name"])
    _set_state(conn, project, item, "planned", "planned", by,
               {"sprint": s["name"]}, sprint=s["name"], planned_at=db.now())
    # Its sprint now runs in the goal's roadmap place (or, planned into a
    # sprint that started, the goal moves to that sprint's place).
    from pmtool import roadmap_order
    roadmap_order.sync(conn, project)
    return get_item(conn, project, item["id"])


@db.atomic
def ack(conn, project, ids, note="", by=PM):
    """The PM saw approved goals and will plan them (docs/roadmap.md,
    section 14): one ``roadmap_item`` ``ack`` event per goal (``note``,
    masked: what it will do and when), so ``needs_pm`` and ``pm request
    wait`` stop counting them; they stay in ``roadmap_to_plan`` until
    planned. All or none: a proposed or removed goal refuses the lot.
    Planned goals, and goals whose acknowledgement still holds when no new
    note is given, are left alone and log nothing. Returns the items."""
    from pmtool import text_mask
    _by(by, "ack")
    items = _many(conn, project, ids)
    for it in items:
        if it["state"] == "proposed":
            raise ValueError(
                "roadmap item #%d is proposed, not approved: only goals the "
                "user approved are acknowledged and planned" % it["id"])
        if it["state"] == "removed":
            raise ValueError("roadmap item #%d was removed by the user: "
                             "nothing is planned for it" % it["id"])
    note = text_mask.prepare(conn, text_mask.AGENT, clean_body(
        "note", note or "", NOTE_MAX, allow_empty=True))
    note = " ".join(note.split())
    out, ts = [], None
    for it in items:
        if it["state"] != "approved" or (not it["pm_waiting"]
                                         and not note):
            out.append(it)
            continue
        if ts is None:
            ts = db.now()
            _ensure(conn, project, ts)
        extra = {"note": note} if note else None
        _log_item(conn, project, "ack", it, by, extra)
        out.append(get_item(conn, project, it["id"]))
    return out


@db.atomic
def unplan_sprint(conn, project, sprint, by=PM):
    """Sprint ``sprint`` is being deleted (:mod:`pmtool.sprint_delete`,
    inside its transaction): every item planned into it goes back to
    ``approved`` (``sprint`` and ``planned_at`` cleared, ``approved_at``
    kept), so the PM plans it again and nothing the user approved is lost.
    Logs a ``roadmap_item`` ``unplan`` event ``{from: "planned", sprint}``
    per item. Returns the items."""
    if by not in (YOU, PM):
        by = PM
    rows = conn.execute(
        "SELECT * FROM roadmap_items WHERE project = ? AND state ="
        " 'planned' AND sprint = ? ORDER BY position, id",
        (project, sprint)).fetchall()
    out = [_set_state(conn, project, _item(conn, r), "approved", "unplan",
                      by, {"sprint": sprint}, sprint=None, planned_at=None)
           for r in rows]
    from pmtool import roadmap_order
    roadmap_order.sync(conn, project)
    return out
