"""``/api/burnup``: a sprint's burn-up series."""

import types

from pmtool import burnup, cli
from pmtool.routes import route
from pmtool.routes.core import require_project


@route("GET", "burnup", query="project=&sprint=", doc="""``burnup.burnup``
       (as ``pm stats --burnup --json``): a sprint's scope/started/completed
       series; ``sprint`` defaults to the active one; ``all`` or no active
       sprint -> 400, unknown project/sprint -> 404""")
def sprint_burnup(req):
    """Same sprint selector as ``/api/stats``, but per sprint only."""
    project = require_project(req.conn, req.query.get("project"), "burnup")
    raw = req.query.get("sprint", "")
    sel = (cli._sprint_selector(types.SimpleNamespace(sprint=raw))
           if raw.strip() else None)
    # ValueError ("all", no active sprint) -> 400, KeyError -> 404.
    return burnup.burnup(req.conn, project, sel)
