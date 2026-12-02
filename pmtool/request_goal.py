"""Goal requests ("planner mode" of Ask the PM): a bigger goal typed in the
board's request box becomes a goal handed to the PM, who plans it as a
sprint with tasks.

No migration: everything lives in the rows requests already have.

* The assistant records the goal in its result (``pm request result``),
  next to ``understood`` and ``assumptions``: ``goal: {title, outcome,
  outline: [...], constraints: [...]}``, checked by :func:`clean_goal`. A
  goal result files no tasks: one that lists tasks is refused, and so is
  one while tasks the assistant filed for the request are still there
  (:func:`check_none_filed`; its run has ``PM_REQUEST`` set, and ``pm
  task add`` records ``source: "request:<id>"``). The request's
  status becomes ``new`` (open for the PM, like an instruction) and its
  ``request_update`` event carries ``goal`` (the title), so the Activity
  feed and the Inbox word it as a hand-over.
* The PM plans it: ``pm request close N --status planned --sprint NAME
  [--task SLUG ...]`` (:func:`record_plan`). It writes a PM message ``{kind:
  "plan", sprint, tasks, new_sprint}`` (logged with ``via: "close"``, so it
  stops the request waiting and is not a reply) and adds the tasks to the
  request's ``task_slugs``; the close event carries ``sprint`` and
  ``tasks``. Without ``--task``, the tasks are the sprint's tasks tied
  to the request (:func:`default_tasks`: filed by its assistant, or by the
  PM with ``pm task add ... --request N``), never the sprint's other
  tasks; with none, the close is refused. Plans recorded before this
  rule keep their task list (it is stored in the plan message).
* Undo before the plan withdraws the goal (:func:`withdraw`); after it,
  Undo drops the plan's tasks still untouched in Backlog and the request
  waits on the PM again. When that leaves the sprint made for the plan
  (``new_sprint``) empty and still planned, it is deleted too
  (:func:`drop_empty_sprint`; the undo says ``sprint_deleted``); when the
  sprint stays (it was there before, or other work is in it), the
  request's next line says so (``UNDONE_KEPT``).

:func:`goals_to_plan` lists the goal requests the PM still has to plan,
acknowledged or not (``goals_to_plan`` in ``pm status --json``). Standard
library only.
"""

import json
import os

from pmtool import db, requests_store as rs, sprint_text

# The request assistant runs with PM_REQUEST=<project>:<id>; `pm task add`
# records ``source: "request:<id>"`` in the task_add event, so the server
# knows which tasks the assistant filed for which request.
ENV = "PM_REQUEST"

TITLE_MAX, OUTCOME_MAX, ITEM_MAX = 120, 1000, 300
OUTLINE_MOST, CONSTRAINTS_MOST = 15, 10
REASON = "goal to plan as a sprint"
WITHDRAWN = "the user withdrew the goal"
# When the PM reads a request: it checks every couple of minutes while
# a PM session runs (pm request wait, skills/pm/SKILL.md), and nothing reads
# it while none runs. Every "when" the user is told uses these words.
SOON = "within a few minutes while a PM session is running"
NEXT = ("The PM replies here " + SOON + ", then plans it: a new sprint "
        "with its tasks, queued after the active sprint unless you said "
        "it's urgent. The sprint and its tasks show here once they're "
        "filed.")
WITHDRAWN_NEXT = ("You withdrew it; the PM sees that " + SOON + " and "
                  "plans nothing for it.")
# Withdrawn before the PM said anything: closed, nothing waits on the PM.
WITHDRAWN_CLOSED = ("You withdrew it before the PM planned it, so nothing "
                    "was planned. Ask again if you change your mind.")
UNDONE_DELETED = ("You undid the plan, and %s, made for it and left "
                  "empty, was deleted. The request waits on the PM again.")
UNDONE_KEPT = ("You undid the plan and its tasks were removed; %s stays (it "
               "was there before the plan, or other work is in it). The "
               "request waits on the PM again.")
NEXT_PLANNED = ("Its tasks start when the PM starts %s; open the sprint to "
                "follow them.")


def _line(field, v, n, required=False):
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise ValueError("%s must be a string" % field)
    v = " ".join(v.split())
    if required and not v:
        raise ValueError("%s is missing or empty" % field)
    if len(v) > n:
        raise ValueError("%s is longer than %d characters" % (field, n))
    return v


def _lines(field, v, most):
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        raise ValueError("%s must be a list of strings" % field)
    out = [x for x in (_line(field, s, ITEM_MAX) for s in v) if x]
    if len(out) > most:
        raise ValueError("%s: at most %d" % (field, most))
    return out


def clean_goal(v):
    """The result's ``goal``, checked: ``{title, outcome, outline,
    constraints}``, or None when there is none (missing, null or ``{}``).
    The title is required; the outline may be empty. Its text is masked
    with the rest of the result message (``requests_store.add_message``
    masks a JSON body value by value)."""
    if v is None or v == {} or v == "":
        return None
    if not isinstance(v, dict):
        raise ValueError("goal must be an object {title, outcome, outline, "
                         "constraints}")
    unknown = set(v) - {"title", "outcome", "outline", "constraints"}
    if unknown:
        raise ValueError("goal: unknown field(s) %s (use title, outcome, "
                         "outline, constraints)" % ", ".join(sorted(unknown)))
    return {"title": _line("goal title", v.get("title"), TITLE_MAX, True),
            "outcome": _line("goal outcome", v.get("outcome"), OUTCOME_MAX),
            "outline": _lines("goal outline", v.get("outline"),
                              OUTLINE_MOST),
            "constraints": _lines("goal constraints", v.get("constraints"),
                                  CONSTRAINTS_MOST)}


def check_result(out, goal):
    """Fold a cleaned ``goal`` into the cleaned result ``out`` (in place):
    a goal goes with no tasks; ``understood`` may be left out then."""
    if goal is None:
        return out
    if out["tasks"]:
        raise ValueError("a goal result files no tasks: the PM plans the "
                         "goal into a sprint and files its tasks. Record "
                         "either tasks (ordinary work) or a goal, not both")
    out["goal"] = goal
    if not out["understood"]:
        out["understood"] = "You want: %s." % goal["title"].rstrip(".")
    return out


def env_value(project, rid):
    return "%s:%d" % (project, int(rid))


def env_source(project):
    """``"request:<id>"`` when this process is the assistant of a request
    of ``project`` (:data:`ENV`), else None: the ``source`` of a task it
    files."""
    p, _, rid = (os.environ.get(ENV) or "").rpartition(":")
    return "request:" + rid if p == project and rid.isdigit() else None


def filed_for(conn, project, rid):
    """Slugs of the tasks still there that the assistant of request
    ``rid`` filed (task_add events with ``source: "request:<id>"``)."""
    rows = conn.execute(
        "SELECT t.slug FROM events e JOIN tasks t ON t.id = e.task_id"
        " WHERE e.project = ? AND e.kind = 'task_add' AND"
        " json_extract(e.data, '$.source') = ? AND e.id = (SELECT MAX(id)"
        " FROM events WHERE kind = 'task_add' AND task_id = t.id)"
        " ORDER BY e.id",
        (project, "request:%d" % int(rid))).fetchall()
    return list(dict.fromkeys(r[0] for r in rows))


def check_none_filed(conn, project, req):
    """A goal result is refused while tasks the assistant filed for this
    request (:func:`filed_for`) are still there, listed or not."""
    slugs = filed_for(conn, project, req["id"])
    if slugs:
        raise ValueError(
            "a goal result files no tasks, but you filed %s for this "
            "request: drop %s (pm task drop SLUG --yes) and record the "
            "goal, or record %s as tasks instead of a goal" % (
                ", ".join(slugs), "it" if len(slugs) == 1 else "them",
                "it" if len(slugs) == 1 else "them"))


# ---------------------------------------------------------------- the plan

def latest(msgs, kind):
    for m in reversed(msgs):
        if m.get("kind") == kind:
            return m
    return None


def plan_of(msgs):
    """The PM's latest plan message's data, or None."""
    m = latest(msgs, "plan")
    return m["data"] if m else None


def _sprint(conn, project, name):
    """The open sprint ``name`` (through the identifier check), or
    ValueError/KeyError saying what to do."""
    name = db._clean_sprint_name(name)
    s = db.get_sprint(conn, project, name)
    if s is None:
        raise KeyError("no sprint %s in project %r: add it first with pm "
                       "sprint add %s --goal ..."
                       % (sprint_text.named(name), project,
                          sprint_text.named(name)))
    if s["status"] == "closed":
        raise ValueError("sprint %s is closed: plan the goal into an open "
                         "sprint" % sprint_text.named(s["name"]))
    return s


def default_tasks(conn, project, req, sprint):
    """The tasks of ``sprint`` tied to request ``req``, in the order they
    were filed: those its assistant filed and those the PM filed with ``pm
    task add ... --request N`` (both record ``source: "request:<id>"``,
    :func:`filed_for`). Never the sprint's other tasks: a task filed after
    the request is not its task because of when it was filed."""
    out = []
    for slug in filed_for(conn, project, req["id"]):
        t = db.get_task(conn, project, slug)
        if t is not None and t["sprint"] == sprint:
            out.append(slug)
    return out


def task_source(conn, project, rid=None):
    """The ``source`` of a task ``pm task add`` files: ``"request:<id>"``
    for ``--request N`` (the request must exist in ``project``), else the
    assistant's own (:func:`env_source`), else None."""
    if rid is None:
        return env_source(project)
    try:
        n = int(str(rid).strip().lstrip("#"))
    except ValueError:
        raise ValueError("invalid request id %r" % (rid,)) from None
    return "request:%d" % rs.get_request(conn, project, n)["id"]


def _no_tasks(conn, project, rid, sprint):
    """The refusal of a plan with no task tied to request ``rid``."""
    from pmtool.sprint_label import sprint_label
    elsewhere = filed_for(conn, project, rid)  # none of them in ``sprint``
    return ValueError(
        "no task in %s is tied to request #%d%s: file the goal's tasks "
        "with pm task add SLUG TITLE --sprint %s --request %d, or name them "
        "with --task SLUG (repeatable)" % (
            sprint_label(sprint, lower=True), rid,
            " (%s, tied to it, %s in another sprint)" % (
                ", ".join(elsewhere), "is" if len(elsewhere) == 1 else "are")
            if elsewhere else "", sprint_text.named(sprint), rid))


def record_plan(conn, project, rid, sprint, slugs=()):
    """Tie request ``rid`` to the sprint the PM planned it into: ``{sprint,
    tasks, new_sprint}``, written as a PM plan message. ``slugs``: the
    tasks (default :func:`default_tasks`); each must be in that sprint.
    A plan with no task is refused (nothing would start for the goal)."""
    req = rs.get_request(conn, project, rid)
    s = _sprint(conn, project, sprint)
    slugs = list(slugs) or default_tasks(conn, project, req, s["name"])
    if not slugs:
        raise _no_tasks(conn, project, req["id"], s["name"])
    for slug in slugs:
        t = db.get_task(conn, project, slug)
        if t is None:
            raise KeyError("no task %r in project %r" % (slug, project))
        if t["sprint"] != s["name"]:
            raise ValueError("task %r is in %s, not %s: file the goal's "
                             "tasks with --sprint %s" % (
                                 slug, sprint_text.named(t["sprint"],
                                                         quoted=False)
                                 or "no sprint",
                                 sprint_text.named(s["name"], quoted=False),
                                 sprint_text.named(s["name"])))
    new = conn.execute(
        "SELECT (SELECT MIN(id) FROM events WHERE project = ? AND kind ="
        " 'sprint_add' AND json_extract(data, '$.sprint') = ?) > (SELECT"
        " MIN(id) FROM events WHERE project = ? AND kind = 'request_add'"
        " AND json_extract(data, '$.request') = ?)",
        (project, s["name"], project, req["id"])).fetchone()[0]
    data = {"kind": "plan", "sprint": s["name"], "tasks": slugs,
            "new_sprint": bool(new), "status": s["status"]}
    rs.add_message(conn, project, req["id"], json.dumps(data), author="pm",
                   via="close")
    return data


def plan_view(plan, tasks, conn, project):
    """The view's ``plan``: ``{sprint, sprint_status, new_sprint,
    task_slugs, tasks}`` (``tasks``: the view's task rows of the plan's
    slugs; ``sprint_status``: None when the sprint is gone)."""
    if plan is None:
        return None
    s = db.get_sprint(conn, project, plan.get("sprint") or "")
    by = {t["slug"]: t for t in tasks}
    slugs = list(plan.get("tasks") or [])
    return {"sprint": plan.get("sprint"),
            "sprint_status": s["status"] if s else None,
            "new_sprint": bool(plan.get("new_sprint")),
            "task_slugs": slugs,
            "tasks": [by.get(x, {"slug": x, "exists": False}) for x in slugs]}


def undone_after_plan(msgs):
    """Whether the user's Undo came after the PM's plan."""
    p, u = latest(msgs, "plan"), latest(msgs, "undo")
    return bool(p and u and u["id"] > p["id"])


def label(phase, req, goal, plan, msgs):
    """The board's label for a goal request, or None (the usual one)."""
    from pmtool.sprint_label import sprint_label
    u = latest(msgs, "undo")
    if u and u["data"].get("withdrawn"):
        return "Withdrawn"
    if req["status"] == "declined":
        return "Declined" if phase == "closed" else "Withdrawn"
    if plan:
        if undone_after_plan(msgs) and req["status"] != "planned":
            return "You undid the plan"
        return "Planned as %s" % sprint_label(plan["sprint"], lower=True)
    if phase in ("done", "sent", "closed") and goal:
        return "Handed to the PM to plan"
    return None


def next_text(goal, plan, undo=None, undone=False, closed=False):
    """The request's next line. ``undo``: the latest Undo's data;
    ``undone``: it came after the plan (:func:`undone_after_plan`);
    ``closed``: the request is declined (a goal withdrawn before the PM
    said anything is closed at once, :func:`withdraw`)."""
    from pmtool.sprint_label import sprint_label
    if (undo or {}).get("withdrawn"):
        return WITHDRAWN_CLOSED if closed else WITHDRAWN_NEXT
    if plan and (undo or {}).get("sprint_deleted") == plan.get("sprint"):
        return UNDONE_DELETED % sprint_label(plan["sprint"], lower=True)
    if plan and undone and not (undo or {}).get("kept"):
        # Every task taken back, the sprint left in place: nothing of the
        # plan will start with it.
        return UNDONE_KEPT % sprint_label(plan["sprint"], lower=True)
    if plan:
        return NEXT_PLANNED % sprint_label(plan["sprint"], lower=True)
    return NEXT if goal else None


# ---------------------------------------------------------------- undo

def can_withdraw(req, goal, plan, msgs):
    u = latest(msgs, "undo")
    return bool(goal and not plan and req["status"] not in
                ("declined", "planned", "working")
                and not (u and u["data"].get("withdrawn")))


def withdraw(conn, project, req, goal, msgs, say):
    """Undo of a goal the PM hasn't planned: the user takes it back. With
    no word from the PM yet it is simply withdrawn (``declined``, no longer
    waiting); once the PM has replied it stays open, so the PM hears of it
    (``waiting_reason``: the user withdrew the goal)."""
    # "withdrawn" first: the event's preview shows it, so the Activity feed
    # words the row as a withdrawal (static/feed-rows.js).
    out = {"withdrawn": goal["title"], "removed": [], "kept": []}
    say(conn, project, req["id"], "you", dict({"kind": "undo"}, **out))
    if not any(m["author"] == "pm" for m in msgs):
        # Its request_update carries withdrawn: the feed's row is the
        # withdrawal above, not a second "Request N closed".
        rs.update_request(conn, project, req["id"], status="declined",
                          extra={"withdrawn": True})
    return out


def drop_empty_sprint(conn, project, rid, plan):
    """After Undo took back every task of request ``rid``'s ``plan``:
    delete the plan's sprint when it was made for this request
    (``new_sprint``) and is now empty and still planned, and no other
    request's plan names it. Its name, or None when it stays."""
    from pmtool import sprint_delete
    if not plan.get("new_sprint") or not plan.get("sprint"):
        return None
    try:
        return sprint_delete.delete_sprint(conn, project, plan["sprint"],
                                           plans_ok=(rid,))["sprint"]
    except (KeyError, ValueError):
        return None


# ---------------------------------------------------------------- status

def goals_to_plan(conn, project, views):
    """``[{id, title, outcome, outline, constraints, acknowledged, since,
    body}]``: goal requests with no plan yet that are not declined,
    acknowledged or not (from ``views``: :func:`pmtool.assistant.view`
    results of the open requests)."""
    out = []
    for v in views:
        g, req = v.get("goal"), v["request"]
        if not g or v.get("plan") or v["phase"] == "closed" or \
                req["status"] in ("declined", "working") or \
                (v.get("undo") or {}).get("withdrawn"):
            continue
        out.append(dict(g, id=req["id"],
                        acknowledged=v["pm_waiting"] is None,
                        since=req["updated"], body=req["body"][:200]))
    return out


def fmt_goals(goals, user=True):
    """``pm status``'s line for :func:`goals_to_plan`. The titles (the
    user's or the request assistant's words) are quoted when an agent
    reads it (``user`` False; :mod:`pmtool.ref_fence`)."""
    from pmtool import ref_fence
    return ("Goals to plan as a sprint: %s (pm request show N; plan each "
            "with pm sprint add, pm task add ... --request N and pm request "
            "close N --status planned --sprint NAME)" % "; ".join(
                "#%d %s%s" % (g["id"], ref_fence.quote(g["title"], user=user),
                              " (acknowledged)" if g["acknowledged"] else "")
                for g in goals))
