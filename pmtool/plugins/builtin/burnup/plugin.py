"""``/api/x/burnup``: a sprint's burn-up series (built-in plugin ``burnup``;
the board module is ``static/burnup.js``, the computation stays in
``pmtool/burnup.py``, which ``pm stats --burnup`` uses too).

A closed sprint's burn-up is what was true at its close: tasks done as
duplicates are out of scope as they were at the close (from the events), so
its final point agrees with that close's retro (done + carried; duplicates
left out) even after a duplicate is reopened or a task marked a duplicate
later. An open sprint's uses the tasks' state now, as every other count
(``db.done_duplicate``)."""

import types

from pmtool import burnup, cli
from pmtool.routes.core import require_project


# GET /api/x/burnup?project=&sprint=: ``burnup.burnup``
# (as ``pm stats --burnup --json``): a sprint's scope/started/completed
# series; ``sprint`` defaults to the active one; ``all`` or no active
# sprint -> 400, unknown project/sprint -> 404
def sprint_burnup(req):
    """Same sprint selector as ``/api/stats``, but per sprint only."""
    project = require_project(req.conn, req.query.get("project"), "burnup")
    raw = req.query.get("sprint", "")
    sel = (cli._sprint_selector(types.SimpleNamespace(sprint=raw))
           if raw.strip() else None)
    # ValueError ("all", no active sprint) -> 400, KeyError -> 404.
    return burnup.burnup(req.conn, project, sel)


def setup(api):
    api.route("GET", "", sprint_burnup)
