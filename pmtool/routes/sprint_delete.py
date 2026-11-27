"""``DELETE /api/sprints/<project>/<sprint>``: delete an empty planned
sprint, as ``pm sprint delete NAME`` does (:mod:`pmtool.sprint_delete`)."""

from pmtool import sprint_delete
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project


@route("DELETE", "sprints/<project>/<sprint>", query="force=", doc="""delete
       an empty planned sprint: {sprint, goal, plans, views, snoozes}
       (views: [{id, name}] still picking it, left as they are; snoozes:
       {moved, until, woke}, the triage items snoozed until it starts); 404 for an unknown
       sprint, 400 when it isn't planned or has tasks or updates, 409 when
       a request's plan names it (``force=1`` deletes it anyway)""")
def delete(req):
    project = require_project(req.conn, req.params["project"], "sprints")
    force = (req.query.get("force") or "") in ("1", "true", "yes")
    try:
        return sprint_delete.delete_sprint(req.conn, project,
                                           req.params["sprint"], force=force,
                                           by="you")
    except sprint_delete.PlannedInto as e:
        raise HTTPError(409, str(e)) from None
