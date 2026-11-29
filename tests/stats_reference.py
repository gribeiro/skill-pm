"""``pm stats`` as it read the store before stats-without-decoding-every-event:
every task with :func:`db.list_tasks`, every status event and every run
event decoded in Python. Kept as the reference the new reads must match
exactly (tests/test_stats_reads.py, scripts/spike/bench_serve.py). Not
product code; only the reads are copied, the counting is the product's
(:func:`pmtool.stats.task_stats` and :func:`pmtool.stats.aggregate`)."""

import json

from pmtool import db, runs, stats


def status_history(conn, project):
    out = {}
    for r in conn.execute(
            "SELECT ts, task_id, data FROM events WHERE kind = 'status' AND"
            " task_id IS NOT NULL AND project = ? ORDER BY id", (project,)):
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        out.setdefault(r["task_id"], []).append(
            (r["ts"], data.get("to") if isinstance(data, dict) else None))
    return out


def runs_by_task(conn, project):
    rows = conn.execute(
        "SELECT * FROM events WHERE project = ? AND kind IN (?, ?, ?)"
        " AND task_id IS NOT NULL ORDER BY id",
        (project, runs.START, runs.FINISH, runs.TRANSCRIPT))
    by = {}
    for r in rows.fetchall():
        d = dict(r)
        try:
            d["data"] = json.loads(d["data"]) if d["data"] else {}
        except ValueError:
            d["data"] = {"raw": d["data"]}
        by.setdefault(d["task_id"], []).append(d)
    return {tid: runs._pair(evs) for tid, evs in by.items()}


def old_stats(conn, project, sprint=None):
    """The old ``stats.stats``, line for line, on the old reads."""
    aggregate = stats.aggregate
    empty = {"project": project, "scope": "all", "sprints": [], "tasks": [],
             "totals": aggregate([]), "slowest": [], "reworked": []}
    if db.get_project(conn, project) is None:
        if sprint not in (None, "*"):
            raise KeyError("no sprint %r in project %r" % (sprint, project))
        return empty
    name = db.sprint_scope(conn, project, sprint)
    all_tasks = db.list_tasks(conn, project)
    if name is not None:
        sprints = [db.get_sprint(conn, project, name)]
        all_tasks = [t for t in all_tasks if t["sprint"] == name]
    else:
        sprints = db.list_sprints(conn, project)
    sevents = status_history(conn, project)
    by_task = runs_by_task(conn, project)
    tstats = [stats.task_stats(conn, project, t, sevents.get(t["id"], []),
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
            "slowest": [t["slug"] for t in timed[:stats.SLOWEST]],
            "reworked": [t["slug"] for t in tstats if t["rework"] > 0]}
