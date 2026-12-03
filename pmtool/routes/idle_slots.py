"""``GET /api/projects/<name>/slots``: worker slots free while tasks are
ready, and the PM's stated hold (:mod:`pmtool.idle_slots`), for the line
the board shows near the sprint strip (``static/idle-slots.js``). Reads
only."""

from pmtool import db, idle_slots
from pmtool.routes import HTTPError, route


@route("GET", "projects/<name>/slots", doc="""{project, idle_slots, hold}:
       ``idle_slots`` is null when all is well, else {max_workers, running,
       free, ready, ready_here, ready_here_count, ready_in_planned_sprints,
       ready_in_planned_count, stale_runs, hold} (the supervisor's slots,
       as ``needs_pm.idle_slots``); ``hold`` the PM's stated hold {reason,
       since, until, by, minutes_left} or null; with per-model slots also
       ``pools``: every pool's entry (``model`` null: the shared one,
       first), ``idle_slots`` being the first; 404 unknown project""")
def get_slots(req):
    name = req.params["name"]
    if db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name)
    es = idle_slots.entries(req.conn, name)
    out = {"project": name,
           "idle_slots": idle_slots.public(es[0]) if es else None,
           "hold": idle_slots.active_hold(
               idle_slots.hold_record(req.conn, name))}
    if es and "model" in es[0]:
        out["pools"] = [idle_slots.public(e) for e in es]
    return out
