"""``/api/stats``: the ``pm stats --json`` payload."""

import types

from pmtool import cli, stats
from pmtool.routes import route
from pmtool.routes.core import require_project


@route("GET", "stats", query="project=&sprint=", doc="""``stats.stats`` (as
       ``pm stats --json``); ``project`` is required, ``sprint`` defaults to
       the active sprint (else all), ``all`` = every sprint; unknown
       project/sprint -> 404""")
def project_stats(req):
    project = require_project(req.conn, req.query.get("project"), "stats")
    raw = req.query.get("sprint", "")
    # Same selector as ``pm stats --sprint``; blank means the default.
    sel = (cli._sprint_selector(types.SimpleNamespace(sprint=raw))
           if raw.strip() else None)
    return stats.stats(req.conn, project, sel)
