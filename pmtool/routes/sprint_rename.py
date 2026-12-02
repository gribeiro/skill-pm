"""``POST /api/sprints/<project>/<sprint>/rename``: rename a sprint, as
``pm sprint rename OLD NEW`` does (:mod:`pmtool.sprint_rename`), as you.

It starts or stops no agent, so it carries no LAN rule
(:mod:`pmtool.lan_rules`), as the sprint delete and sprint update routes
next to it: the write checks (Origin, page token) are the router's."""

from pmtool import db, sprint_rename, sprint_text
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project

FIELDS = ("name", "dry_run")


@route("POST", "sprints/<project>/<sprint>/rename", doc="""{name,
       dry_run?}: rename a sprint of any status, as ``pm sprint rename``:
       {project, from, to, status, number, counts, dry_run} (``counts``:
       the rows that follow, by place); ``dry_run`` changes nothing; 404
       for an unknown sprint, 400 (``field: name``) for a refused name""")
def rename(req):
    project = require_project(req.conn, req.params["project"], "sprints")
    unknown = sorted(set(req.body) - set(FIELDS))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(FIELDS)))
    name = req.body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPError(400, "Type the new name first.", field="name")
    old = req.params["sprint"]
    if db.get_sprint(req.conn, project, old) is None:
        raise KeyError("no sprint %s in project %r"
                       % (sprint_text.named(old), project))
    try:
        if req.body.get("dry_run"):
            return sprint_rename.plan(req.conn, project, old, name)
        return sprint_rename.rename(req.conn, project, old, name, by="you")
    except ValueError as e:
        raise HTTPError(400, str(e), field="name") from None
