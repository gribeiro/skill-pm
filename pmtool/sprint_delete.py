"""Delete an empty planned sprint (``pm sprint delete NAME``, ``DELETE
/api/sprints/<project>/<sprint>``).

Only a sprint that is still ``planned`` and has no tasks (archived ones
included) and no sprint updates can go: anything else has history worth
keeping. A sprint a goal request's plan points at (the PM planned the goal
into it: :mod:`pmtool.request_goal`) is refused unless ``force``; the plan
then keeps the sprint's name and shows it as deleted. The delete logs a
``sprint_delete`` event ``{sprint, goal, position, plans}`` (``plans``: the
ids of the requests whose plan named it). Standard library only; no
migration.
"""

import json

from pmtool import db


class PlannedInto(ValueError):
    """Refused: a request's plan names the sprint (``plans``: their ids)."""

    def __init__(self, message, plans):
        super().__init__(message)
        self.plans = plans


def plans_naming(conn, project, name):
    """Ids of the requests whose latest plan (a PM ``plan`` message) names
    sprint ``name``, sorted."""
    latest = {}
    for rid, body in conn.execute(
            "SELECT m.request_id, m.body FROM request_messages m JOIN"
            " requests r ON r.id = m.request_id WHERE r.project = ? AND"
            " m.author = 'pm' ORDER BY m.id", (project,)):
        try:
            d = json.loads(body)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("kind") == "plan":
            latest[rid] = d.get("sprint")
    return sorted(rid for rid, s in latest.items() if s == name)


def why_not(conn, project, s):
    """None when sprint row ``s`` can be deleted (ignoring plans), else
    why not, as a sentence part."""
    if s["status"] != "planned":
        return "it is %s; only a planned sprint can be deleted" % s["status"]
    n = conn.execute("SELECT COUNT(*) FROM tasks WHERE project = ? AND"
                     " sprint = ?", (project, s["name"])).fetchone()[0]
    if n:
        return ("it has %d task%s (archived ones count); move them out "
                "first" % (n, "" if n == 1 else "s"))
    n = conn.execute("SELECT COUNT(*) FROM sprint_updates WHERE project = ?"
                     " AND sprint = ?", (project, s["name"])).fetchone()[0]
    if n:
        return "it has %d sprint update%s" % (n, "" if n == 1 else "s")
    return None


def delete_sprint(conn, project, name, force=False, plans_ok=()):
    """Delete the empty planned sprint ``name``; returns ``{sprint, goal,
    plans}``. KeyError: no such sprint; ValueError: not planned, not
    empty, or a request's plan names it (``force``: delete anyway;
    ``plans_ok``: request ids whose plan may name it)."""
    clean = " ".join(str(name or "").split())
    s = db.get_sprint(conn, project, clean)
    if s is None:
        raise KeyError("no sprint %r in project %r" % (clean, project))
    why = why_not(conn, project, s)
    if why:
        raise ValueError("can't delete sprint %r: %s" % (s["name"], why))
    plans = plans_naming(conn, project, s["name"])
    others = [r for r in plans if r not in set(plans_ok)]
    if others and not force:
        raise PlannedInto(
            "can't delete sprint %r: request%s %s %s planned into it; use "
            "--force to delete it anyway (the plan keeps the name and shows "
            "it as deleted)" % (
                s["name"], "" if len(others) == 1 else "s",
                ", ".join("#%d" % r for r in others),
                "was" if len(others) == 1 else "were"), others)
    data = {"sprint": s["name"], "goal": s["goal"] or "",
            "position": s["position"], "plans": plans}
    with conn:
        conn.execute("DELETE FROM sprints WHERE id = ?", (s["id"],))
        db._log(conn, project, "sprint_delete", None, data)
    return {"sprint": s["name"], "goal": s["goal"] or "", "plans": plans}
