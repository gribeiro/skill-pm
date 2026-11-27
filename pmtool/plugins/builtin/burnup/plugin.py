"""``/api/x/burnup``: a sprint's burn-up series (built-in plugin ``burnup``;
the board module is ``static/burnup.js``, the computation stays in
``pmtool/burnup.py``, which ``pm stats --burnup`` uses too).

Duplicates: a task done as a duplicate is out of scope by its state now, as
in every count (``db.done_duplicate``; the scope of a closed sprint agrees
with its strip). What a closed sprint completed is as at its close, from
the events: a task that was a done duplicate then is never counted
completed, even reopened after the close (that close's retro listed it
under duplicates, not done)."""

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
