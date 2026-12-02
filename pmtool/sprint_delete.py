"""Delete an empty planned sprint (``pm sprint delete NAME``, ``DELETE
/api/sprints/<project>/<sprint>``).

Only a sprint that is still ``planned`` and has no tasks (archived ones
included) and no sprint updates can go: anything else has history worth
keeping. A sprint a goal request's plan points at (the PM planned the goal
into it: :mod:`pmtool.request_goal`) is refused unless ``force``; the plan
then keeps the sprint's name and shows it as deleted. The delete logs a
``sprint_delete`` event ``{sprint, goal, position, plans}`` (``plans``: the
ids of the requests whose plan named it; ``roadmap``: the ids of the
roadmap items that were planned into it, which go back to ``approved`` in
the same transaction, :func:`pmtool.roadmap.unplan_sprint`). Standard
library only; no migration.

What else names the sprint (leftovers-s15):

* Saved views whose definition picks it (``sprint: NAME``) are reported,
  not edited (``views: [{id, name}]``): they are the user's, and the board
  shows such a view as filtering on a deleted sprint.
* Triage items snoozed until it starts (``sprint:NAME``, set by "the next
  sprint") would come due at once. They move to the next planned sprint
  (the first one left, which is what "the next sprint" means now), logged
  as a ``triage_snooze`` with ``moved_from``; when no planned sprint is
  left they wake (``new``, a ``triage_reopen`` with ``moved_from``), as
  the sprint they waited for will never start. ``snoozes: {moved: [ids],
  until: NAME or None, woke: [ids]}``.
"""

import json

from pmtool import db, sprint_text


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
                "first (pm task update SLUG --sprint OTHER, or --sprint \"\" "
                "for none) or delete them (pm task drop SLUG)"
                % (n, "" if n == 1 else "s"))
    n = conn.execute("SELECT COUNT(*) FROM sprint_updates WHERE project = ?"
                     " AND sprint = ?", (project, s["name"])).fetchone()[0]
    if n:
        return "it has %d sprint update%s" % (n, "" if n == 1 else "s")
    return None


def views_naming(conn, project, name):
    """``[{id, name}]`` of the saved views whose definition picks sprint
    ``name``, in their order."""
    from pmtool import views
    return [{"id": v["id"], "name": v["name"]} for v in views.list_views(conn, project)
            if (v.get("definition") or {}).get("sprint") == name]


def _move_snoozes(conn, project, name, by):
    """Move the triage items snoozed until sprint ``name`` starts (it is
    being deleted, inside the caller's transaction): to the next planned
    sprint, or wake them when none is left."""
    from pmtool import triage
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM triage WHERE project = ? AND status = 'snoozed' AND"
        " snoozed_until = ? ORDER BY id", (project, triage.SPRINT_PREFIX + name))]
    nxt = triage.next_sprint(conn, project) if ids else None
    out = {"moved": [], "until": nxt["name"] if nxt else None, "woke": []}
    for i in ids:
        item = triage.get_item(conn, project, i)
        if nxt:
            until = triage.SPRINT_PREFIX + nxt["name"]
            triage._set(conn, i, snoozed_until=until)
            db._log(conn, project, "triage_snooze", None,
                    triage._data(item, by, until=until, moved_from=name))
            out["moved"].append(i)
        else:
            triage._set(conn, i, status="new", snoozed_until=None)
            db._log(conn, project, "triage_reopen", None,
                    triage._data(item, by, was="snoozed", moved_from=name))
            out["woke"].append(i)
    return out


def delete_sprint(conn, project, name, force=False, plans_ok=(), by="pm"):
    """Delete the empty planned sprint ``name``; returns ``{sprint, goal,
    plans, views, snoozes, roadmap}`` (see the module docstring).
    KeyError: no such sprint; ValueError: not planned, not empty, or a request's plan names
    it (``force``: delete anyway; ``plans_ok``: request ids whose plan may
    name it). ``by``: who deleted it, for the triage events."""
    clean = " ".join(str(name or "").split())
    s = db.get_sprint(conn, project, clean)
    if s is None:
        raise KeyError("no sprint %s in project %r"
                       % (sprint_text.named(clean), project))
    why = why_not(conn, project, s)
    if why:
        raise ValueError("can't delete sprint %s: %s"
                         % (sprint_text.named(s["name"]), why))
    plans = plans_naming(conn, project, s["name"])
    others = [r for r in plans if r not in set(plans_ok)]
    if others and not force:
        raise PlannedInto(
            "can't delete sprint %s: request%s %s %s planned into it; use "
            "--force to delete it anyway (the plan keeps the name and shows "
            "it as deleted)" % (
                sprint_text.named(s["name"]), "" if len(others) == 1 else "s",
                ", ".join("#%d" % r for r in others),
                "was" if len(others) == 1 else "were"), others)
    data = {"sprint": s["name"], "goal": s["goal"] or "",
            "position": s["position"], "plans": plans}
    named = views_naming(conn, project, s["name"])
    from pmtool import roadmap
    with conn:
        conn.execute("DELETE FROM sprints WHERE id = ?", (s["id"],))
        items = roadmap.unplan_sprint(conn, project, s["name"],
                                      by="you" if by == "you" else "pm")
        data["roadmap"] = [i["id"] for i in items]
        db._log(conn, project, "sprint_delete", None, data)
        snoozes = _move_snoozes(conn, project, s["name"], by)
    return {"sprint": s["name"], "goal": s["goal"] or "", "plans": plans,
            "views": named, "snoozes": snoozes, "roadmap": data["roadmap"]}
