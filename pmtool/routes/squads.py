"""Squad routes: ``/api/squads`` rows for the board's squad pages."""

import os

from pmtool import gitops, models, squad_actions, squad_reach, squads
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project


def project_repo(req, project):
    """Find the project checkout using the same discovery as a fresh Start."""
    with gitops.invocation_cache():
        repo = squad_reach.wake_repo(req.conn, project, {},
                                     getattr(req.server, "repo_hint", None))
    return repo if repo and os.path.isdir(repo) else None


def board_rows(req, project, *args, **kwargs):
    with gitops.invocation_cache():
        return squads.board_rows(req.conn, project, *args,
                                 repo=project_repo(req, project), **kwargs)


def _flag(req, key):
    v = (req.query.get(key) or "0").strip().lower()
    if v not in ("0", "1", "true", "false", ""):
        raise HTTPError(400, "%r must be 0 or 1" % key, field=key)
    return v in ("1", "true")


@route("GET", "squads", query="project=&sprint=&archived=", doc="""one row
       per squad plus the ``(supervisor)`` bucket: counts, needs-you,
       in-progress tasks (all tasks unless ``sprint``); archived squads
       only with ``archived=1`` (each row has ``archived``,
       ``archived_at``); ``archived: {count, shown, names}`` either way;
       each squad row has ``lead_action`` and ``lead_controls``
       (``routes/squad_actions.py``; its ``can_*`` say what the client
       asking may do)""")
def squad_rows(req):
    project = require_project(req.conn, req.query.get("project"), "squads")
    sprint = req.query.get("sprint") or "*"
    shown = _flag(req, "archived")
    names = []
    registry = models.list_models(req.conn)
    rows = board_rows(req, project, sprint, archived=shown, hidden=names,
                      registry=registry)
    squad_actions.decorate(req.conn, project, rows, client=req,
                           registry=registry)
    return {"project": project, "sprint": None if sprint == "*" else sprint,
            "squads": rows,
            "archived": {"count": len(names), "shown": shown,
                         "names": names}}


@route("GET", "squads/<project>/<name>", doc="""one such row (an
       archived squad's too)""")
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
    registry = models.list_models(conn)
    row = [r for r in board_rows(req, project, archived=True, registry=registry)
           if r["name"] == name][0]
    squad_actions.decorate(conn, project, [row], client=req, registry=registry)
    return {"project": project, "squad": row}


def squad_tasks(conn, project, squad, tasks):
    """{"squad": name, "tasks": ...} for ``/api/tasks?squad=``."""
    require_project(conn, project, "squad filter")
    keep = {t["id"] for t in squads.tasks_in(conn, project, squad, tasks)}
    name = (squad if squad == squads.SUPERVISOR
            else squads.get_squad(conn, project, squad)["name"])
    return {"squad": name, "tasks": [t for t in tasks if t["id"] in keep]}
