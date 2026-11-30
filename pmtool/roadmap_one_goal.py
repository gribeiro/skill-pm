"""One roadmap goal per sprint (docs/roadmap.md, section 17).

The user decided that a sprint holds at most one roadmap goal. The rule
is a check in code, not a schema constraint: :func:`refuse_second` runs
where a goal gets its sprint (:func:`pmtool.roadmap.mark_planned`, the
only write that sets ``roadmap_items.sprint``; ``pm roadmap planned``
calls it, and no board route plans a goal). Rows written before the rule
are left as they are: :func:`shared_sprints` lists them, read only, for
``pm roadmap show`` and the roadmap read (``shared_sprints``).

With one goal per sprint, a planned goal's tasks are its sprint's tasks,
plus the tasks filed for it with ``pm task add --roadmap ID`` wherever they
are, each counted once: :func:`progress`. A goal that shares its sprint
with another (an old row) counts only the tasks filed for it, and says
which goals it shares the sprint with, so no task is counted for two
goals. Standard library only."""

from pmtool import db


def _label(name, lower=False):
    from pmtool.sprint_label import sprint_label
    return sprint_label(name, lower=lower)


def holder(conn, project, sprint, iid):
    """The goal other than ``iid`` already planned into ``sprint``
    (``{id, title}``), or None."""
    row = conn.execute(
        "SELECT id, title FROM roadmap_items WHERE project = ? AND state ="
        " 'planned' AND sprint = ? AND id != ? ORDER BY position, id LIMIT 1",
        (project, sprint, int(iid))).fetchone()
    return {"id": row["id"], "title": row["title"]} if row else None


def refusal(iid, sprint, held):
    """The plain sentence that refuses planning goal ``iid`` into
    ``sprint``, which already holds goal ``held``."""
    return ("%s already holds roadmap goal #%d (%s), and a sprint holds "
            "one roadmap goal: plan goal #%d into its own sprint (pm sprint "
            "add NAME --goal ..., then pm roadmap planned %d --sprint NAME)"
            % (_label(sprint), held["id"], held["title"], iid, iid))


def refuse_second(conn, project, iid, sprint):
    """Raise ValueError when ``sprint`` already holds another goal."""
    held = holder(conn, project, sprint, iid)
    if held is not None:
        raise ValueError(refusal(int(iid), sprint, held))


def sharers(conn, project):
    """``{sprint: [goal id, ...]}`` for every sprint that holds more than
    one planned goal (rows from before the rule), goals in roadmap
    order."""
    out = {}
    for sprint, iid in conn.execute(
            "SELECT sprint, id FROM roadmap_items WHERE project = ? AND"
            " state = 'planned' AND sprint IS NOT NULL AND sprint IN (SELECT"
            " sprint FROM roadmap_items WHERE project = ? AND state ="
            " 'planned' GROUP BY sprint HAVING COUNT(*) > 1) ORDER BY"
            " position, id", (project, project)):
        out.setdefault(sprint, []).append(iid)
    return out


def shared_sprints(conn, project):
    """The read-only check: ``[{sprint, sprint_status, items: [ids]}]``,
    the sprints holding more than one goal today, in the first goal's
    roadmap order. Changes nothing."""
    out = []
    for sprint, ids in sharers(conn, project).items():
        s = db.get_sprint(conn, project, sprint)
        out.append({"sprint": sprint,
                    "sprint_status": s["status"] if s else None,
                    "items": ids})
    return out


def shared_text(shared):
    """``pm roadmap show``'s line for :func:`shared_sprints`, or ""."""
    if not shared:
        return ""
    parts = ["%s holds goals %s" % (
        _label(s["sprint"]), " and ".join("#%d" % i for i in s["items"]))
        for s in shared]
    return ("Planned before the one-goal-per-sprint rule, left as they are: "
            "%s. Their cards count only the tasks filed for each goal."
            % "; ".join(parts))


def _sprint_slugs(conn, project, sprint):
    return [r[0] for r in conn.execute(
        "SELECT slug FROM tasks WHERE project = ? AND sprint = ? ORDER BY id",
        (project, sprint))]


def progress(conn, project, item, shared=None):
    """``{done, total, shared_with}`` for ``item`` (an item dict with
    ``id``, ``state``, ``sprint`` and ``tasks``, the slugs filed for it).
    A planned goal alone in its sprint: those tasks and its sprint's,
    each once; otherwise only the tasks filed for it, and ``shared_with``
    the other goals planned into the same sprint. Counted by
    :func:`db.count_tasks` (a done duplicate is left out)."""
    if shared is None:
        shared = sharers(conn, project)
    slugs = list(item.get("tasks") or ())
    others = []
    if item.get("state") == "planned" and item.get("sprint"):
        others = [i for i in shared.get(item["sprint"], ())
                  if i != item["id"]]
        if not others:
            for s in _sprint_slugs(conn, project, item["sprint"]):
                if s not in slugs:
                    slugs.append(s)
    tasks = [t for t in (db.get_task(conn, project, s) for s in slugs) if t]
    c = db.count_tasks(tasks)
    return {"done": c.get("done", 0), "total": c["total"],
            "shared_with": others}
