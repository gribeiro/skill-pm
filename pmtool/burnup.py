"""Sprint burn-up series from the event log (``pm stats --burnup``,
``GET /api/x/burnup`` from the built-in ``burnup`` plugin).

Read-only, no schema of its own: the series is replayed from the
``task_add``, ``update``, ``status`` and ``task_delete`` events that
:mod:`pmtool.db` logs for every write. At each point in time:

* ``scope``: tasks in the sprint at that moment (added, moved in or out,
  deleted and carried tasks all count where they were);
* ``started``: of those, tasks that had ever moved to ``in_progress`` (or
  were done: a task moved straight to done counts as started too, so the
  lines nest: completed <= started <= scope);
* ``completed``: of those, tasks whose status was ``done`` (a reopened task
  drops out again).

A sprint runs from ``started`` (or ``created`` for a sprint closed before
sprints had start dates) to ``closed``, or to now while it is open. The
step between points is picked from that span (minutes for a short sprint,
hours, then days) so there are at most :data:`MAX_POINTS` + 1 points; the
last point is always the end. For a closed sprint the tasks it carried over
at close still count at the end, and events after the close are ignored.
``ideal`` is a straight line from 0 at the start to the final scope at the
close, for closed sprints only (open sprints have no end date).

Tasks with no events (imported, or from before the event log) are treated
as having had their current sprint and status all along.

Duplicates follow the one rule (:func:`db.done_duplicate`): a task done as
a duplicate is out of the sprint's scope altogether, by its state now, as
the sprint strip and every other count (so a closed sprint's scope agrees
with the strip's count plus what it carried). What a closed sprint
completed is what was true at its close: a task that was a done duplicate
at the ``sprint_close`` event (marked one by ``relation_add`` and not
unmarked, and done, replayed from the events) is never counted completed,
even when it was reopened after the close and so is in scope again; that
close's retro listed it under ``duplicates``, not ``done``
(burnup-duplicate-reopened-after-close). Standard library only.
"""

import json
import math
from datetime import datetime, timezone

from pmtool import db, sprint_text

MAX_POINTS = 48
# Candidate steps in seconds, smallest first; past the last one the step
# is a whole number of days.
STEPS = (60, 120, 300, 600, 900, 1800, 3600, 2 * 3600, 3 * 3600, 6 * 3600,
         12 * 3600, 86400, 2 * 86400, 7 * 86400, 14 * 86400, 30 * 86400)
KINDS = ("task_add", "update", "status", "task_delete")
STARTED = ("in_progress", "review", "done")


def parse_ts(ts):
    """Epoch seconds for a ``db.now()`` timestamp, or None."""
    d = db._parse_now_ts(ts)
    return int(d.timestamp()) if d is not None else None


def fmt_ts(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def pick_step(span):
    """The smallest step in :data:`STEPS` that gives at most MAX_POINTS
    intervals over ``span`` seconds (whole days beyond the last one)."""
    span = max(int(span), 0)
    for s in STEPS:
        if math.ceil(span / s) <= MAX_POINTS:
            return s
    return 86400 * math.ceil(span / (86400 * MAX_POINTS))


def unit_of(step):
    return "minute" if step < 3600 else "hour" if step < 86400 else "day"


def sample_times(start, end):
    """``[start, start + step, ..., end]`` (end always last, no repeats)."""
    end = max(end, start)
    step = pick_step(end - start)
    times = list(range(start, end, step)) or [start]
    if times[-1] != end:
        times.append(end)
    return times, step


def _sprint_change(ev):
    """``(old, new)`` sprint of an update/status event, or None."""
    changes = ev["data"].get("changes")
    ch = changes.get("sprint") if isinstance(changes, dict) else None
    return (ch.get("old"), ch.get("new")) if isinstance(ch, dict) else None


def _baseline(evs, task, name):
    """Whether a task was in sprint ``name`` before its first sprint move:
    that move's ``old``, else (no moves at all) its current sprint. Also
    what a ``task_add`` from before sprints existed (no ``sprint`` key)
    means: such tasks got their sprint from the migration, not an event."""
    for ev in evs:
        ch = _sprint_change(ev)
        if ch is not None:
            return ch[0] == name
    return task is not None and task.get("sprint") == name


def _initial(evs, task, base):
    """A task's state before its first event:
    [exists, in sprint, status, ever started, baseline]."""
    if evs and evs[0]["kind"] == "task_add":
        return [False, False, "backlog", False, base]
    status = None
    for ev in evs:
        if ev["kind"] == "task_add":
            break
        if ev["kind"] == "status":
            status = ev["data"].get("from")
            break
    if status is None:
        status = task["status"] if task is not None else "backlog"
    return [True, base, status, status in STARTED, base]


def _apply(st, ev, name):
    kind, data = ev["kind"], ev["data"]
    if kind == "task_add":
        inside = data["sprint"] == name if "sprint" in data else st[4]
        st[:4] = [True, inside, "backlog", False]
        return
    if kind == "task_delete":
        st[0] = False
        return
    ch = _sprint_change(ev)
    if ch is not None:
        st[1] = ch[1] == name
    if kind == "status":
        st[2] = data.get("to") or st[2]
        if st[2] in STARTED:
            st[3] = True


def series(name, start, end, events, tasks, skip=(), cutoff=None,
           uncredited=()):
    """The burn-up points for sprint ``name``.

    ``start``/``end``: epoch seconds. ``events``: dicts with ``id``, ``ts``
    (epoch), ``task_id``, ``kind`` and ``data`` (a dict) of the
    :data:`KINDS`, oldest first. ``tasks``: the current tasks (``id``,
    ``sprint``, ``status``). ``skip``: event ids to ignore (a closed
    sprint's carry-over moves); ``cutoff``: ignore events with a larger id;
    ``uncredited``: task ids never counted completed (a closed sprint's
    done duplicates at its close).

    Returns ``(points, step)``; a point is ``{t, scope, started,
    completed}`` with ``t`` an ISO timestamp.
    """
    every = {}
    for e in events:
        every.setdefault(e["task_id"], []).append(e)
    events = [e for e in events if e["id"] not in skip
              and (cutoff is None or e["id"] <= cutoff)]
    by_task = {}
    for e in events:
        by_task.setdefault(e["task_id"], []).append(e)
    current = {t["id"]: t for t in tasks}
    states = {}
    for tid in set(every) | set(current):
        task = current.get(tid)
        states[tid] = _initial(by_task.get(tid, []), task,
                               _baseline(every.get(tid, []), task, name))
    # Replayed in time order (ids are only nearly so: clocks can step back).
    events.sort(key=lambda e: (e["ts"], e["id"]))
    times, step = sample_times(start, end)
    points, i = [], 0
    for t in times:
        while i < len(events) and events[i]["ts"] <= t:
            _apply(states[events[i]["task_id"]], events[i], name)
            i += 1
        scope = started = completed = 0
        for tid, (exists, inside, status, ever, _) in states.items():
            if exists and inside:
                scope += 1
                done = status == "done"
                started += 1 if ever or done else 0
                completed += 1 if done and tid not in uncredited else 0
        points.append({"t": fmt_ts(t), "scope": scope, "started": started,
                       "completed": completed})
    return points, step


def _load_events(conn, project):
    out = []
    for r in conn.execute(
            "SELECT id, ts, task_id, kind, data FROM events WHERE project = ?"
            " AND task_id IS NOT NULL AND kind IN (%s) ORDER BY id"
            % ",".join("?" * len(KINDS)), (project,) + KINDS):
        ts = parse_ts(r["ts"])
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        if ts is None or not isinstance(data, dict):
            continue
        out.append({"id": r["id"], "ts": ts, "task_id": r["task_id"],
                    "kind": r["kind"], "data": data})
    return out


def _close_marks(conn, project, sprint, events):
    """``(cutoff, skip)`` for a closed sprint: the sprint_close event id and
    the ids of the moves that carried its unfinished tasks on."""
    cutoff = None
    for r in conn.execute("SELECT id, data FROM events WHERE project = ? AND"
                          " kind = 'sprint_close' ORDER BY id", (project,)):
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        if isinstance(data, dict) and data.get("sprint") == sprint["name"]:
            cutoff = r["id"]
    if cutoff is None:
        return None, set()
    carried = sprint.get("retro", {}).get("carried") or []
    tids = {db.task_id(project, s) for s in carried if isinstance(s, str)}
    last = {}
    for e in events:
        ch = _sprint_change(e)
        if (e["id"] < cutoff and e["task_id"] in tids and ch is not None
                and ch[0] == sprint["name"] and ch[1] != sprint["name"]):
            last[e["task_id"]] = e["id"]
    return cutoff, set(last.values())


def _done_duplicates_at(conn, project, cutoff, events, tasks):
    """Ids of the tasks that were done duplicates at event id ``cutoff``
    (a sprint's close): marked a duplicate (``relation_add`` on the
    duplicate's side, not removed since) and done then. A task's status
    then is the ``to`` of its last ``status`` event up to ``cutoff``, else
    the ``from`` of its first one after, else its status now."""
    marked = set()
    for r in conn.execute(
            "SELECT task_id, kind, data FROM events WHERE project = ? AND"
            " task_id IS NOT NULL AND kind IN ('relation_add',"
            " 'relation_remove') AND id <= ? ORDER BY id", (project, cutoff)):
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict) or data.get("kind") != "duplicate" \
                or data.get("role"):
            continue
        (marked.add if r["kind"] == "relation_add" else marked.discard)(
            r["task_id"])
    status = {t["id"]: t["status"] for t in tasks}
    before, after = {}, {}
    for e in events:
        if e["kind"] != "status" or e["task_id"] not in marked:
            continue
        if e["id"] <= cutoff:
            before[e["task_id"]] = e["data"].get("to")
        else:
            after.setdefault(e["task_id"], e["data"].get("from"))
    return {tid for tid in marked
            if before.get(tid, after.get(tid, status.get(tid))) == "done"}


def burnup(conn, project, sprint=None, now=None):
    """The burn-up payload for a sprint of ``project``.

    ``sprint``: None = the active sprint, else a name (KeyError if
    unknown). ``"*"`` or no active sprint -> ValueError. ``now``: epoch
    seconds for an open sprint's end (default: the current time).

    Returns ``{project, sprint, status, start, end, step_seconds, unit,
    points, ideal, totals}``; ``points`` is [] (and start/end None) for a
    sprint that hasn't started.
    """
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % (project,))
    if sprint == "*":
        raise ValueError("the burn-up is per sprint; pass --sprint NAME")
    name = db.sprint_scope(conn, project, sprint)
    if name is None:
        raise ValueError("no active sprint in project %r; pass --sprint NAME"
                         % (project,))
    s = db.get_sprint(conn, project, name)
    out = {"project": project, "sprint": name, "status": s["status"],
           "start": None, "end": None, "step_seconds": None, "unit": None,
           "points": [], "ideal": None,
           "totals": {"scope": 0, "started": 0, "completed": 0}}
    start = parse_ts(s["started"] or (s["created"] if s["status"] == "closed"
                                      else None))
    if start is None:
        return out
    events = _load_events(conn, project)
    cutoff, skip = None, set()
    if s["status"] == "closed":
        end = parse_ts(s["closed"]) or start
        cutoff, skip = _close_marks(conn, project, s, events)
    else:
        end = int(now if now is not None else
                  datetime.now(timezone.utc).timestamp())
    end = max(end, start)
    # Tasks done as duplicates (pmtool.relations) were never in scope; one
    # reopened (not done, still a duplicate_of) counts again, as in the
    # sprint strip (static/sprint.js). A closed sprint never credits a
    # task that was a done duplicate at its close.
    tasks = db.list_tasks(conn, project)
    uncredited = (_done_duplicates_at(conn, project, cutoff, events, tasks)
                  if cutoff is not None else set())
    dups = {t["id"] for t in tasks if db.done_duplicate(t)}
    events = [e for e in events if e["task_id"] not in dups]
    points, step = series(name, start, end, events,
                          [t for t in tasks if t["id"] not in dups], skip,
                          cutoff, uncredited)
    last = points[-1]
    out.update({"start": fmt_ts(start), "end": fmt_ts(end),
                "step_seconds": step, "unit": unit_of(step), "points": points,
                "totals": {k: last[k] for k in
                           ("scope", "started", "completed")}})
    if s["status"] == "closed" and s["started"]:
        out["ideal"] = [{"t": out["start"], "completed": 0},
                        {"t": out["end"], "completed": last["scope"]}]
    return out


def fmt_text(data):
    head = "burn-up for %s / %s (%s" % (
        data["project"], sprint_text.named(data["sprint"], quoted=False),
        data["status"])
    if not data["points"]:
        return head + ")\nnot started yet: no points"
    step = data["step_seconds"]
    n = step // {"minute": 60, "hour": 3600, "day": 86400}[data["unit"]]
    head += ", %d-%s steps)" % (n, data["unit"])
    rows = [["time", "scope", "started", "completed"]]
    for p in data["points"]:
        rows.append([p["t"].replace("T", " ").rstrip("Z"), str(p["scope"]),
                     str(p["started"]), str(p["completed"])])
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    return "\n".join([head] + ["  ".join(c.ljust(w) for c, w in
                                         zip(r, widths)).rstrip()
                               for r in rows])
