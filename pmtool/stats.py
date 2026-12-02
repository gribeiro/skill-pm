"""Delivery stats from the event log: cycle time, runs, rework, success.

Read-only. Per task, ``cycle_seconds`` runs from the first ``status``
event into ``in_progress`` to the last one into ``done`` (None if the task
is not done or has no such events, e.g. imported or backfilled tasks).
Runs come from :mod:`pmtool.runs`. Standard library only.
"""

from pmtool import db, relations, runs, sprint_text

OUTCOMES = runs.OUTCOMES
SLOWEST = 5

# The event data is read by SQLite (json_extract), never decoded in
# Python: data that isn't valid JSON, or isn't an object, has no field,
# as when it was decoded (archive.last_done does the same).
_FIELD = "CASE WHEN json_valid(data) THEN json_extract(data, '$.%s') END"

# What stats reads of each task (list_tasks order needs priority, created).
_COLUMNS = ("id", "project", "slug", "title", "status", "sprint",
            "priority", "created")

# Up to this many tasks in scope (a sprint's), their events are read task
# by task (idx_events_task); above it, by kind over the whole project
# (idx_events_kind), which SQLite picks on its own. On 5,000 tasks and
# 50,000 events (CPU, at load 50 to 70): 0.1 ms instead of 13 for a
# sprint of 4 tasks, 19 instead of 33 for 714, but 120 instead of 46 for
# 3,892.
PROBE_MAX = 1000


def _events(conn, project, select, kinds, task_ids):
    """``SELECT <select> FROM events`` of ``project`` with a kind in
    ``kinds``, oldest first: of every task (``task_ids`` None) or of
    those tasks only."""
    args = [project] + list(kinds)
    if task_ids is None:
        index, tasks = "", "IS NOT NULL"
    else:
        index = (" INDEXED BY idx_events_task"
                 if len(task_ids) <= PROBE_MAX else "")
        tasks = db.IN_IDS
        args.append(db.id_list(task_ids))
    sql = ("SELECT %s FROM events%s WHERE project = ? AND kind IN (%s) AND"
           " task_id %s" % (select, index, ", ".join("?" * len(kinds)),
                            tasks))
    return conn.execute(sql + " ORDER BY id", args)


def _status_events(conn, project, task_ids=None):
    """``{task_id: [(ts, to), ...]}`` for the done tasks of ``project``
    (or of ``task_ids``), reduced to what :func:`cycle_seconds` reads:
    the first move into ``in_progress`` and the last into ``done``, in
    that order, each read by SQLite from the event data. Same cycle times
    as the whole :func:`db.status_history` (a task that is not done has
    none either way)."""
    if task_ids is None:
        task_ids = [r[0] for r in conn.execute(
            "SELECT id FROM tasks WHERE project = ? AND status = 'done'",
            (project,))]
    out = {}
    if not task_ids:
        return out
    first, last = {}, {}
    for tid, ts, to in _events(conn, project, "task_id, ts, " + _FIELD % "to",
                               ("status",), task_ids):
        if to == "in_progress":
            first.setdefault(tid, ts)
        elif to == "done":
            last[tid] = ts
    for tid in set(first) | set(last):
        out[tid] = ([(first[tid], "in_progress")] if tid in first else []) \
            + ([(last[tid], "done")] if tid in last else [])
    return out


def _tasks(conn, project, sprint=None):
    """The project's tasks (``sprint``: only that sprint's) in
    :func:`db.list_tasks` order, with only the fields stats reads
    (``duplicate_of`` too, from the relations), in two statements: no
    deps, labels, sub-tasks or details."""
    where, args = ["project = ?"], [project]
    if sprint is not None:
        where.append("sprint = ?")
        args.append(sprint)
    tasks = db._select_tasks(conn, where, args, _COLUMNS)
    dup_of = {}
    # The last non-"related" row naming the task first, in primary key
    # order, as relations.decorate_many picks it.
    for tid, other in conn.execute(
            "SELECT task_id, other_id FROM task_relations WHERE task_id IN"
            " (SELECT id FROM tasks WHERE " + " AND ".join(where) + ") AND"
            " kind != 'related' ORDER BY task_id, other_id, kind", args):
        dup_of[tid] = other
    for t in tasks:
        other = dup_of.get(t["id"])
        t["duplicate_of"] = relations._slug_of(project, other) if other \
            else None
    return tasks


def _runs_by_task(conn, project, task_ids=None):
    """``{task_id: [run, ...]}`` with what stats reads of a run (how many,
    ``finished``, ``outcome``), from the start and finish events only and
    only the finish's ``outcome``, read by SQLite; of every task, or of
    ``task_ids``. As in :func:`runs.runs_by_task`, each start is a run
    and a finish closes an open run if there is one (which one doesn't
    change a count) and is ignored otherwise; ``seconds`` is not read."""
    by = {}
    if task_ids is not None and not task_ids:
        return by
    for tid, kind, ts, outcome in _events(
            conn, project, "task_id, kind, ts, CASE WHEN kind = '%s' THEN %s"
            " END" % (runs.FINISH, _FIELD % "outcome"),
            (runs.START, runs.FINISH), task_ids):
        rs, open_runs = by.setdefault(tid, ([], []))
        if kind == runs.START:
            r = {"finished": None, "outcome": None, "seconds": None}
            rs.append(r)
            open_runs.append(r)
        elif open_runs:
            r = open_runs.pop()
            r["finished"], r["outcome"] = ts, outcome
    return {tid: rs for tid, (rs, _) in by.items()}


# One definition for pm stats and the sprint retro (lives in db, which
# stats imports; db cannot import stats).
cycle_seconds = db.cycle_seconds


def task_stats(conn, project, task, status_events, task_runs=None):
    """One task's stats; ``task_runs``: its runs when the caller read them
    for every task at once (:func:`runs.runs_by_task`)."""
    rs = (runs.list_runs(conn, project, task["slug"]) if task_runs is None
          else task_runs)
    s = runs._summary(rs)
    outcomes = {o: 0 for o in OUTCOMES}
    for r in rs:
        if r["finished"] is not None and r["outcome"] in outcomes:
            outcomes[r["outcome"]] += 1
    return {"slug": task["slug"], "title": task["title"],
            "status": task["status"], "sprint": task.get("sprint"),
            "duplicate": db.done_duplicate(task),
            "cycle_seconds": cycle_seconds(task, status_events),
            "runs": s["runs"], "rework": s["rework"], "open_run": s["open"],
            "finished_runs": sum(1 for r in rs if r["finished"] is not None),
            "outcomes": outcomes}


def _ratio(num, den):
    return round(num / den, 4) if den else None


def aggregate(tasks):
    """``{done, total, avg_cycle_seconds, rework_rate, success_rate, runs,
    finished_runs, ok_runs, reworked}`` over task stats.

    ``rework_rate`` = done tasks with rework / done tasks; ``success_rate``
    = ok runs / finished runs. Both None when the denominator is 0.
    Tasks done as duplicates (:func:`pmtool.db.done_duplicate`) are
    counted apart (``duplicates``), not in ``done``, ``total`` or the cycle
    time: they aren't delivered work. A reopened duplicate counts."""
    dups = sum(1 for t in tasks if t.get("duplicate"))
    tasks = [t for t in tasks if not t.get("duplicate")]
    done = [t for t in tasks if t["status"] == "done"]
    cycles = [t["cycle_seconds"] for t in tasks
              if t["cycle_seconds"] is not None]
    finished = sum(t["finished_runs"] for t in tasks)
    ok = sum(t["outcomes"]["ok"] for t in tasks)
    reworked = sum(1 for t in done if t["rework"] > 0)
    return {"done": len(done), "total": len(tasks),
            "avg_cycle_seconds": (int(round(sum(cycles) / len(cycles)))
                                  if cycles else None),
            "rework_rate": _ratio(reworked, len(done)),
            "success_rate": _ratio(ok, finished),
            "runs": sum(t["runs"] for t in tasks),
            "finished_runs": finished, "ok_runs": ok,
            "reworked": reworked, "duplicates": dups}


def stats(conn, project, sprint=None):
    """Stats for ``project``. ``sprint``: None = the active sprint if any,
    else all; ``"*"`` = all; else a sprint name (KeyError if unknown).

    Returns ``{project, scope, sprints, tasks, totals, slowest, reworked}``.
    ``sprints`` has one entry per sprint in scope (plus an ``unscheduled``
    entry with ``name`` None when the scope is all and such tasks exist).
    """
    empty = {"project": project, "scope": "all", "sprints": [], "tasks": [],
             "totals": aggregate([]), "slowest": [], "reworked": []}
    if db.get_project(conn, project) is None:
        if sprint not in (None, "*"):
            raise KeyError("no sprint %s in project %r"
                           % (sprint_text.named(sprint), project))
        return empty
    name = db.sprint_scope(conn, project, sprint)
    # One snapshot; only the tasks in scope (and their events) are read.
    with db.read_tx(conn):
        all_tasks = _tasks(conn, project, name)
        sprints = ([db.get_sprint(conn, project, name)] if name is not None
                   else db.list_sprints(conn, project))
        ids = None if name is None else [t["id"] for t in all_tasks]
        sevents = _status_events(conn, project, [
            t["id"] for t in all_tasks if t["status"] == "done"])
        by_task = _runs_by_task(conn, project, ids)
    tstats = [task_stats(conn, project, t, sevents.get(t["id"], []),
                         by_task.get(t["id"], []))
              for t in all_tasks]

    groups = []
    for s in sprints:
        mine = [t for t in tstats if t["sprint"] == s["name"]]
        groups.append(dict({"name": s["name"], "goal": s["goal"],
                            "status": s["status"], "started": s["started"],
                            "closed": s["closed"]}, **aggregate(mine)))
    if name is None:
        known = {s["name"] for s in sprints}
        loose = [t for t in tstats if t["sprint"] not in known]
        if loose:
            groups.append(dict({"name": None, "goal": "",
                                "status": "unscheduled", "started": None,
                                "closed": None}, **aggregate(loose)))

    timed = [t for t in tstats if t["cycle_seconds"] is not None
             and not t["duplicate"]]
    timed.sort(key=lambda t: (-t["cycle_seconds"], t["slug"]))
    return {"project": project, "scope": name if name is not None else "all",
            "sprints": groups, "tasks": tstats, "totals": aggregate(tstats),
            "slowest": [t["slug"] for t in timed[:SLOWEST]],
            "reworked": [t["slug"] for t in tstats if t["rework"] > 0]}


# ---------------------------------------------------------------- text

def fmt_duration(seconds):
    """``2h 14m``-style; ``-`` for None."""
    if seconds is None:
        return "-"
    s = int(seconds)
    if s < 60:
        return "%ds" % s
    m, s = divmod(s, 60)
    if m < 60:
        return "%dm" % m if not s else "%dm %ds" % (m, s)
    h, m = divmod(m, 60)
    if h < 24:
        return "%dh %dm" % (h, m)
    d, h = divmod(h, 24)
    return "%dd %dh" % (d, h)


def _pct(r):
    return "-" if r is None else "%d%%" % round(r * 100)


def _table(rows):
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip()
            for r in rows]


def _row(label, status, a):
    return [label, status, "%d/%d" % (a["done"], a["total"]),
            fmt_duration(a["avg_cycle_seconds"]), _pct(a["rework_rate"]),
            "%s (%d/%d)" % (_pct(a["success_rate"]), a["ok_runs"],
                            a["finished_runs"])]


def fmt_text(data):
    head = "stats for %s (%s)" % (
        data["project"],
        "all sprints" if data["scope"] == "all" else data["scope"])
    if not data["tasks"]:
        return head + "\nno tasks"
    rows = [["sprint", "status", "done", "avg cycle", "rework", "success"]]
    for g in data["sprints"]:
        rows.append(_row(g["name"] or "(unscheduled)",
                         g["status"] if g["name"] else "-", g))
    if len(data["sprints"]) != 1:
        rows.append(_row("total", "", data["totals"]))
    lines = [head] + _table(rows)

    by_slug = {t["slug"]: t for t in data["tasks"]}
    if data["slowest"]:
        lines.append("slowest:")
        lines += ["  " + l for l in _table(
            [[s, fmt_duration(by_slug[s]["cycle_seconds"]),
              by_slug[s]["sprint"] or "-"] for s in data["slowest"]])]
    if data["reworked"]:
        lines.append("rework:")
        rows = []
        for s in data["reworked"]:
            t = by_slug[s]
            oc = ", ".join("%d %s" % (n, o) for o, n in t["outcomes"].items()
                           if n)
            if t["open_run"]:
                oc = (oc + ", " if oc else "") + "1 open"
            rows.append([s, "%d rework" % t["rework"],
                         "%d runs: %s" % (t["runs"], oc), t["status"]])
        lines += ["  " + l for l in _table(rows)]
    return "\n".join(lines)
