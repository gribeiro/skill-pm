"""``GET /api/plugin-suggestions/<project>/arrived``: the plugins built
from this project's plugin suggestions that ``pm merge`` recorded as
arrived, and whether the user has enabled each one
(:func:`pmtool.plugin_suggest_arrive.arrived_list`). The board does not
discover project plugins (it has no repository root), so Settings' block
of plugins built from a suggestion reads this, not ``GET /api/plugins``.
Read only: enabling stays ``pm plugin enable NAME`` in a terminal."""

from pmtool import db
from pmtool.routes import HTTPError, route


@route("GET", "plugin-suggestions/<project>/arrived", doc="""plugins built
       from the project's plugin suggestions that pm merge recorded as
       arrived (``plugin_suggest_arrive.arrived_list``), newest first:
       {project, plugins: [{id, plugin, task, version, digest, arrived_at,
       kind, detector, enabled: null or {at, digest}}]}; ``enabled`` is
       null until the user runs pm plugin enable NAME; an unknown project:
       404""")
def get_arrived(req):
    from pmtool import plugin_suggest_arrive
    project = req.params["project"]
    if db.get_project(req.conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    return {"project": project,
            "plugins": plugin_suggest_arrive.arrived_list(req.conn, project)}
