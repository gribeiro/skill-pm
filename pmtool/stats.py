"""Delivery stats from the event log: cycle time, runs, rework, success.

Read-only. Per task, ``cycle_seconds`` runs from the first ``status``
event into ``in_progress`` to the last one into ``done`` (None if the task
is not done or has no such events, e.g. imported or backfilled tasks).
Runs come from :mod:`pmtool.runs`. Standard library only.
"""

from datetime import datetime, timezone

from pmtool import db, runs

OUTCOMES = runs.OUTCOMES
SLOWEST = 5


def _ts(text):
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _status_events(conn, project):
    """``{task_id: [(ts, to), ...]}`` oldest first."""
    out = {}
    for e in db.list_events(conn, project=project, since=0, limit=None):
        if e["kind"] == "status" and e["task_id"]:
            out.setdefault(e["task_id"], []).append(
                (e["ts"], (e.get("data") or {}).get("to")))
    return out


def cycle_seconds(task, status_events):
    """First move into in_progress -> last move into done, or None."""
    if task["status"] != "done":
        return None
    starts = [ts for ts, to in status_events if to == "in_progress"]
    ends = [ts for ts, to in status_events if to == "done"]
    if not starts or not ends:
        return None
    a, b = _ts(starts[0]), _ts(ends[-1])
    if a is None or b is None or b < a:
        return None
    return int((b - a).total_seconds())


def task_stats(conn, project, task, status_events):
    rs = runs.list_runs(conn, project, task["slug"])
    s = runs.summary(conn, project, task["slug"])
    outcomes = {o: 0 for o in OUTCOMES}
    for r in rs:
        if r["finished"] is not None and r["outcome"] in outcomes:
            outcomes[r["outcome"]] += 1
    return {"slug": task["slug"], "title": task["title"],
            "status": task["status"], "sprint": task.get("sprint"),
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
    = ok runs / finished runs. Both None when the denominator is 0."""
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
            "reworked": reworked}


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
            raise KeyError("no sprint %r in project %r" % (sprint, project))
        return empty
    name = db.sprint_scope(conn, project, sprint)
    all_tasks = db.list_tasks(conn, project)
    if name is not None:
        sprints = [db.get_sprint(conn, project, name)]
        all_tasks = [t for t in all_tasks if t["sprint"] == name]
    else:
        sprints = db.list_sprints(conn, project)
    sevents = _status_events(conn, project)
    tstats = [task_stats(conn, project, t, sevents.get(t["id"], []))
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

    timed = [t for t in tstats if t["cycle_seconds"] is not None]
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
