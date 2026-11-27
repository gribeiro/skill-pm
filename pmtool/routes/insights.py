"""``/api/insights``: the board's /insights page (``pmtool.insights``, the
same payload as ``pm stats --by X --json`` with every grouping). Read-only.
"""

from pmtool import insights
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project

RANGES = {"3": 3, "6": 6, "all": None}


@route("GET", "insights", query="project=&range=&sprint=", doc="""the
       Insights page's numbers over closed sprints (``insights.insights``):
       {project, scope, sprints: [{name, done, cycle: {n, min, q1, median,
       q3, max}, done_by_priority, first_pass, rework_*, runs, qa}],
       totals, models, slowest, groups: {label, priority, model, squad,
       template}, flaky, squads (cost), chart_min, notes}; ``range`` is
       ``3``, ``6`` or ``all`` (default) closed sprints, ``sprint`` one
       sprint by name instead; unknown project/sprint -> 404""")
def get_insights(req):
    project = require_project(req.conn, req.query.get("project"),
                              "insights")
    raw = (req.query.get("range") or "all").strip().lower()
    if raw not in RANGES:
        raise HTTPError(400, "range must be 3, 6 or all", field="range")
    sprint = " ".join((req.query.get("sprint") or "").split()) or None
    try:
        return insights.insights(req.conn, project, sprint=sprint,
                                 last=None if sprint else RANGES[raw])
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
