"""Insights over a set of sprints: the numbers behind ``pm stats --by``
(the board's old /insights page and its ``GET /api/insights`` went with
insights-page-2; the page now shows the analyst's insights and the
findings, ``pmtool/findings.py``).

Read-only, no schema of its own: everything is replayed from the event log
and the task rows, with the rules ``pm stats`` uses (:mod:`pmtool.stats`):

* a task done as a duplicate (:func:`pmtool.db.done_duplicate`) is not
  delivered work: it is counted under ``duplicates`` only, never in done,
  cycle time or rework; a reopened duplicate counts like any task;
* archived tasks count like any other (archiving only hides them);
* cycle time runs from the first move into ``in_progress`` to the last move
  into ``done`` (:func:`pmtool.db.cycle_seconds`);
* rework counts failed or abandoned runs on a task; a task is *first pass* when
  it is done after exactly one run.

Sprints in scope: the closed ones by default (an open sprint's numbers are
still moving), ``last=N`` the last N closed ones, or one named sprint. A
sprint's tasks are the tasks whose sprint it is now (a closed sprint's
unfinished tasks were carried on, so its tasks are what it delivered).

Spreads are reported as ``{n, min, q1, median, q3, max}``: medians, not
means, since one stuck task drags a mean; quartiles only from
:data:`QUARTILES_MIN` values (None below), and readers show the values
themselves when ``n`` < :data:`CHART_MIN`.

Groupings (``groups``) split the tasks in scope by ``label`` (a task counts
under each of its labels, so groups overlap; "(no label)" otherwise),
``priority``, ``squad`` ("(supervisor)" for none), ``model`` (the model of
the task's first worker run: rework is charged to the model that did the
first attempt; "(no run)" otherwise) or ``template`` (the template whose
labels the task has, the one with most labels winning, e.g. board-feature
over feature; "(none)" otherwise: templates leave no other mark).

Squad cost comes from the ``squad_exit`` / ``squad_stop`` events, which
record a lead session's cumulative ``cost_usd`` when it stops. A session
still running has no recorded cost yet, so the numbers are "as of each
session's last stop". Standard library only.
"""

import json
import statistics

from pmtool import db, runs, sprint_text, task_templates

GROUPINGS = ("label", "priority", "model", "squad", "template")
CHART_MIN = 3        # below this many values, show numbers, not a chart
QUARTILES_MIN = 4    # quartiles need at least this many values
SLOWEST = 8
PRIORITIES = ("P0", "P1", "P2")
PHASES = ("queue", "in_progress", "review", "blocked")
NO_GROUP = {"label": "(no label)", "priority": "(none)", "model": "(no run)",
            "squad": "(supervisor)", "template": "(none)"}
COST_KINDS = ("squad_exit", "squad_stop")


# ---------------------------------------------------------------- maths

def spread(values):
    """``{n, min, q1, median, q3, max}`` of numbers (None entries are
    dropped). Quartiles (inclusive method) need QUARTILES_MIN values."""
    vals = sorted(v for v in values if v is not None)
    n = len(vals)
    out = {"n": n, "min": None, "q1": None, "median": None, "q3": None,
           "max": None}
    if not n:
        return out
    out.update(min=vals[0], max=vals[-1], median=_num(statistics.median(vals)))
    if n >= QUARTILES_MIN:
        q = statistics.quantiles(vals, n=4, method="inclusive")
        out.update(q1=_num(q[0]), q3=_num(q[2]))
    return out


def _num(x):
    """Whole numbers stay ints; others are rounded to 1 decimal."""
    return int(x) if float(x).is_integer() else round(float(x), 1)


def ratio(num, den):
    return round(num / den, 4) if den else None


def _ts(text):
    d = db._parse_now_ts(text)
    return int(d.timestamp()) if d is not None else None


# ---------------------------------------------------------------- reading

def _events(conn, project):
    """``{task_id: [event, ...]}`` (status, runs, task_add) oldest first,
    plus the squad cost events and the project's triage items."""
    per_task, cost = {}, []
    rows = conn.execute(
        "SELECT id, ts, task_id, kind, data FROM events WHERE project = ?"
        " AND kind IN ('status', 'run_start', 'run_finish', 'squad_exit',"
        " 'squad_stop') ORDER BY id", (project,)).fetchall()
    for r in rows:
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        ev = {"id": r["id"], "ts": r["ts"], "kind": r["kind"], "data": data}
        if r["kind"] in COST_KINDS:
            cost.append(ev)
        elif r["task_id"]:
            per_task.setdefault(r["task_id"], []).append(ev)
    return per_task, cost


def phases(task, events, end_ts=None):
    """Seconds the task spent in each of PHASES, from its creation to its
    last move into done (or ``end_ts`` / its last status event when not
    done). ``queue`` is time in backlog. None when it has no status
    events (imported tasks)."""
    st = [e for e in events if e["kind"] == "status"]
    if not st:
        return None
    if task["status"] == "done":
        ends = [e["ts"] for e in st if e["data"].get("to") == "done"]
        end = _ts(ends[-1]) if ends else None
    else:
        end = _ts(end_ts) if end_ts else _ts(st[-1]["ts"])
    t = _ts(task["created"])
    cur = st[0]["data"].get("from") or "backlog"
    out = {p: 0 for p in PHASES}
    if t is None or end is None:
        return None
    for e in st:
        at = _ts(e["ts"])
        if at is None or at > end:
            break
        _add(out, cur, max(0, at - t))
        t, cur = max(t, at), e["data"].get("to") or cur
    _add(out, cur, max(0, end - t))
    return out


def _add(out, status, secs):
    key = "queue" if status == "backlog" else status
    if key in out:
        out[key] += secs


def _template_of(labels, templates):
    """The template whose labels are all in ``labels``, most labels first,
    then by name; None if none matches."""
    have = set(labels or ())
    best = None
    for name, tpl in templates:
        want = set(tpl)
        if want and want <= have and (best is None or len(want) > best[0]):
            best = (len(want), name)
    return best[1] if best else None


def _templates():
    try:
        found, _ = task_templates.load_all()
    except Exception:  # noqa: BLE001 - a broken templates dir: no grouping
        return []
    return sorted((n, db.clean_labels(list(t.get("labels") or ())))
                  for n, t in found.items())


def task_rows(conn, project, tasks, per_task, templates):
    """One dict per task with what the aggregates need."""
    out = []
    for t in tasks:
        evs = per_task.get(t["id"], [])
        rs = runs._pair([e for e in evs if e["kind"] in (runs.START,
                                                          runs.FINISH)])
        finished = [r for r in rs if r["finished"] is not None]
        status_evs = [(e["ts"], e["data"].get("to")) for e in evs
                      if e["kind"] == "status"]
        labels = list(t.get("labels") or ())
        out.append({
            "slug": t["slug"], "title": t["title"], "status": t["status"],
            "sprint": t.get("sprint"), "priority": t["priority"],
            "squad": t.get("squad"), "labels": labels,
            "created": t["created"],
            "template": _template_of(labels, templates),
            "duplicate": db.done_duplicate(t),
            "cycle_seconds": db.cycle_seconds(t, status_evs),
            "phases": phases(t, evs),
            "runs": len(rs), "rework": runs.rework_count(rs),
            "model": rs[0]["model"] if rs else None,
            "run_list": [{"model": r["model"], "outcome": r["outcome"],
                          "finished": r["finished"] is not None}
                         for r in rs],
            "finished_runs": len(finished),
            "done_ts": ([ts for ts, to in status_evs if to == "done"]
                        or [None])[-1],
        })
    return out


# ---------------------------------------------------------------- aggregates

def outcomes(rows):
    """``{runs, finished, open, ok, failed, abandoned}`` over the rows'
    runs."""
    out = {"runs": 0, "finished": 0, "open": 0, "ok": 0, "failed": 0,
           "abandoned": 0}
    for t in rows:
        for r in t["run_list"]:
            out["runs"] += 1
            if not r["finished"]:
                out["open"] += 1
                continue
            out["finished"] += 1
            if r["outcome"] in runs.OUTCOMES:
                out[r["outcome"]] += 1
    return out


def summarize(rows):
    """The numbers of one sprint or group: ``{tasks, done, duplicates,
    done_by_priority, cycle, rework_tasks, rework_runs, rework_rate,
    first_pass: {n, ok, rate}, runs: outcomes}``."""
    dups = sum(1 for t in rows if t["duplicate"])
    rows = [t for t in rows if not t["duplicate"]]
    done = [t for t in rows if t["status"] == "done"]
    ran = [t for t in done if t["runs"]]
    first = sum(1 for t in ran if t["runs"] == 1)
    reworked = sum(1 for t in done if t["rework"])
    return {
        "tasks": len(rows), "done": len(done), "duplicates": dups,
        "done_by_priority": {p: sum(1 for t in done if t["priority"] == p)
                             for p in PRIORITIES},
        "cycle": spread(t["cycle_seconds"] for t in done),
        "rework_tasks": reworked,
        "rework_runs": sum(t["rework"] for t in done),
        "rework_rate": ratio(reworked, len(done)),
        "first_pass": {"n": len(ran), "ok": first,
                       "rate": ratio(first, len(ran))},
        "runs": outcomes(rows),
    }


def _qa(rows):
    bugs = [t for t in rows if not t["duplicate"]
            and {"qa", "bug"} <= set(t["labels"])]
    fixed = [t for t in bugs if t["status"] == "done"]
    fix = []
    for t in fixed:
        a, b = _ts(t["created"]), _ts(t["done_ts"])
        if a is not None and b is not None and b >= a:
            fix.append(b - a)
    return {"filed": len(bugs), "fixed": len(fixed), "fix": spread(fix)}


def group_rows(rows, by):
    """``[{key, ...summarize}]`` for grouping ``by``, biggest first."""
    if by not in GROUPINGS:
        raise ValueError("--by must be one of %s, got %r"
                         % (", ".join(GROUPINGS), by))
    buckets = {}
    for t in rows:
        if by == "label":
            keys = t["labels"] or [None]
        else:
            keys = [t.get(by)]
        for k in keys:
            buckets.setdefault(k if k else NO_GROUP[by], []).append(t)
    out = [dict({"key": k}, **summarize(v)) for k, v in buckets.items()]
    out.sort(key=lambda g: (-g["tasks"], g["key"]))
    return out


def models(rows):
    """Run outcomes per model, from the run events (each run counted under
    its own model; "(unknown)" when none was recorded)."""
    by = {}
    for t in rows:
        if t["duplicate"]:
            continue
        for r in t["run_list"]:
            by.setdefault(r["model"] or "(unknown)", []).append(r)
    out = []
    for m, rs in by.items():
        o = outcomes([{"run_list": rs}])
        o["model"] = m
        o["success_rate"] = ratio(o["ok"], o["finished"])
        out.append(o)
    out.sort(key=lambda o: (-o["runs"], o["model"]))
    return out


def slowest(rows, n=SLOWEST):
    timed = [t for t in rows if t["cycle_seconds"] is not None
             and not t["duplicate"]]
    timed.sort(key=lambda t: (-t["cycle_seconds"], t["slug"]))
    return [{k: t[k] for k in ("slug", "title", "sprint", "priority",
                                "cycle_seconds", "phases", "runs")}
            for t in timed[:n]]


def _window(sprints):
    """``(start, end)`` timestamps covering the sprints (None if unknown)."""
    starts = [s.get("started") or s.get("created") for s in sprints]
    ends = [s.get("closed") for s in sprints]
    starts = [s for s in starts if s]
    if not starts:
        return None, None
    end = None if any(e is None for e in ends) else max(ends)
    return min(starts), end


def _within(ts, start, end):
    return ts is not None and (start is None or ts >= start) and (
        end is None or ts <= end)


def squad_cost(cost_events, start=None, end=None):
    """Per squad: ``{squad, cost_usd, sessions, stops}``. A session's
    ``cost_usd`` is cumulative, so each stop adds what it grew by since the
    session's previous stop; only stops inside ``start``..``end`` count."""
    last, out = {}, {}
    for e in cost_events:
        d = e["data"]
        cost = d.get("cost_usd")
        squad, session = d.get("squad"), d.get("session")
        if not squad or not isinstance(cost, (int, float)) or isinstance(
                cost, bool):
            continue
        prev = last.get((squad, session), 0.0)
        grew = cost - prev if cost >= prev else cost  # a restarted counter
        last[(squad, session)] = cost
        if not _within(e["ts"], start, end):
            continue
        row = out.setdefault(squad, {"squad": squad, "cost_usd": 0.0,
                                     "sessions": set(), "stops": 0})
        row["cost_usd"] += grew
        row["sessions"].add(session)
        row["stops"] += 1
    rows = []
    for r in out.values():
        rows.append({"squad": r["squad"], "cost_usd": round(r["cost_usd"], 2),
                     "sessions": len(r["sessions"]), "stops": r["stops"]})
    rows.sort(key=lambda r: (-r["cost_usd"], r["squad"]))
    return rows


def flaky(conn, project, start=None, end=None):
    """Triage items labelled ``flaky`` created inside the window."""
    out = []
    for r in conn.execute("SELECT title, labels, status, created FROM triage"
                          " WHERE project = ? ORDER BY id", (project,)):
        try:
            labels = json.loads(r["labels"] or "[]")
        except ValueError:
            labels = []
        if "flaky" in labels and _within(r["created"], start, end):
            out.append({"title": r["title"], "status": r["status"],
                        "created": r["created"]})
    return out


# ---------------------------------------------------------------- entry

def pick_sprints(conn, project, sprint=None, last=None):
    """The sprint rows in scope, oldest first (see the module doc)."""
    all_sprints = db.list_sprints(conn, project)
    if sprint is not None:
        s = db.get_sprint(conn, project, sprint)
        if s is None:
            raise KeyError("no sprint %s in project %r"
                           % (sprint_text.named(sprint), project))
        return [s], "sprint"
    closed = [s for s in all_sprints if s["status"] == "closed"]
    closed.sort(key=lambda s: (s.get("closed") or "", s["position"],
                               s["id"]))
    if last is not None:
        if int(last) < 1:
            raise ValueError("--last must be 1 or more")
        return closed[-int(last):], "last"
    return closed, "closed"


def insights(conn, project, sprint=None, last=None, by=GROUPINGS):
    """Everything /insights shows, for the sprints in scope::

        {project, scope: {mode, last, sprints}, sprints: [{name, status,
         started, closed, span_seconds, ...summarize, qa}], totals,
         models, slowest, groups: {<by>: [...]}, qa, flaky, squads,
         chart_min, notes}
    """
    by = (by,) if isinstance(by, str) else tuple(by)
    for b in by:
        if b not in GROUPINGS:
            raise ValueError("--by must be one of %s, got %r"
                             % (", ".join(GROUPINGS), b))
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % (project,))
    chosen, mode = pick_sprints(conn, project, sprint, last)
    names = [s["name"] for s in chosen]
    per_task, cost = _events(conn, project)
    tasks = [t for t in db.list_tasks(conn, project) if t.get("sprint")
             in names]
    rows = task_rows(conn, project, tasks, per_task, _templates())
    out_sprints = []
    for s in chosen:
        mine = [t for t in rows if t["sprint"] == s["name"]]
        a, b = _ts(s.get("started")), _ts(s.get("closed"))
        out_sprints.append(dict(
            {"name": s["name"], "status": s["status"],
             "started": s.get("started"), "closed": s.get("closed"),
             "span_seconds": (b - a) if a is not None and b is not None
             else None, "qa": _qa(mine)}, **summarize(mine)))
    start, end = _window(chosen)
    return {
        "project": project,
        "scope": {"mode": mode, "last": last, "sprints": names},
        "sprints": out_sprints,
        "totals": dict(summarize(rows), qa=_qa(rows)),
        "models": models(rows),
        "slowest": slowest(rows),
        "groups": {b: group_rows(rows, b) for b in by},
        "flaky": flaky(conn, project, start, end) if chosen else [],
        "squads": squad_cost(cost, start, end) if chosen else [],
        "chart_min": CHART_MIN,
        "notes": [
            "Duplicates are left out; archived tasks count.",
            "A sprint's tasks are those in it now (unfinished ones were "
            "carried on at close).",
            "Rework counts runs closed as failed or abandoned.",
            "Squad cost is recorded when a lead session stops; a running "
            "session's cost shows after it stops.",
        ],
    }


# ---------------------------------------------------------------- text

def _pct(r):
    return "-" if r is None else "%d%%" % round(r * 100)


def _cycle(c):
    from pmtool.stats import fmt_duration
    if not c["n"]:
        return "-"
    text = fmt_duration(c["median"])
    if c["n"] > 1:
        text += " (%s-%s)" % (fmt_duration(c["min"]), fmt_duration(c["max"]))
    return text


def fmt_by(data, by):
    """``pm stats --by`` text: one row per group, n everywhere."""
    from pmtool.stats import _table
    sc = data["scope"]
    what = {"closed": "all closed sprints",
            "last": "the last %s closed sprints" % sc["last"],
            "sprint": sc["sprints"][0] if sc["sprints"] else ""}[sc["mode"]]
    head = "stats for %s by %s (%s: %d)" % (data["project"], by, what,
                                            len(sc["sprints"]))
    groups = data["groups"].get(by) or []
    if not groups:
        return head + "\nno tasks"
    rows = [[by, "tasks", "done", "median cycle (min-max)", "rework",
             "first pass", "runs ok/finished"]]
    for g in groups:
        fp = g["first_pass"]
        rows.append([g["key"], str(g["tasks"]), str(g["done"]),
                     _cycle(g["cycle"]),
                     "%s (%d/%d)" % (_pct(g["rework_rate"]),
                                     g["rework_tasks"], g["done"]),
                     "%s (%d/%d)" % (_pct(fp["rate"]), fp["ok"], fp["n"]),
                     "%d/%d" % (g["runs"]["ok"], g["runs"]["finished"])])
    lines = [head] + _table(rows)
    if by == "label":
        lines.append("(a task counts under each of its labels)")
    return "\n".join(lines)
