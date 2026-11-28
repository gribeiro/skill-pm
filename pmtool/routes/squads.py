"""Squad routes: ``/api/squads`` rows for the board's squad pages."""

from pmtool import squads
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project


@route("GET", "squads", query="project=&sprint=", doc="""one row per squad
       plus the ``(supervisor)`` bucket: counts, needs-you, in-progress
       tasks (all tasks unless ``sprint``)""")
def squad_rows(req):
    project = require_project(req.conn, req.query.get("project"), "squads")
    sprint = req.query.get("sprint") or "*"
    return {"project": project, "sprint": None if sprint == "*" else sprint,
            "squads": squads.board_rows(req.conn, project, sprint)}


@route("GET", "squads/<project>/<name>", doc="one such row")
def squad_row(req):
    conn = req.conn
    project, name = req.params["project"], req.params["name"]
    require_project(conn, project, "squads")
    if name != squads.SUPERVISOR:
        sq = squads.get_squad(conn, project, name)
        if sq is None:
            raise HTTPError(404, "no squad %r in project %r"
                            % (name, project))
        name = sq["name"]
    row = [r for r in squads.board_rows(conn, project)
           if r["name"] == name][0]
    return {"project": project, "squad": row}


def squad_tasks(conn, project, squad, tasks):
    """{"squad": name, "tasks": ...} for ``/api/tasks?squad=``."""
    require_project(conn, project, "squad filter")
    keep = {t["id"] for t in squads.tasks_in(conn, project, squad, tasks)}
    name = (squad if squad == squads.SUPERVISOR
            else squads.get_squad(conn, project, squad)["name"])
    return {"squad": name, "tasks": [t for t in tasks if t["id"] in keep]}
