"""``GET /api/runs/<project>?slugs=a,b,...``: the runs of many tasks in
one request.

The board's run chips need, for each task with an open run or a failed
one, when the open run started and how the last one ended, which
``/api/stats`` doesn't say (``static/runs.js``). It used to ask
``/api/tasks/<project>/<slug>`` once per such task after every stats
refresh whose counts moved: about 1,000 requests on first load of a
5,000-task board. Now it asks this route once per :data:`MAX_SLUGS`
tasks. Same lists as the task route's ``runs`` (``runs.list_runs``),
read in one statement (``runs.runs_by_task``), cut to what a chip uses.
"""

import json

from pmtool import db, runs
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project

# Slugs per request: the board splits a longer list (runs.js CHUNK).
MAX_SLUGS = 200

# What a run chip reads of each run (runs.js info()).
FIELDS = ("run", "started", "finished", "outcome")


@route("GET", "runs/<project>", query="slugs=", doc="""the runs of up to
       200 tasks (``slugs``, comma-separated): ``{project, runs: {slug:
       [{run, started, finished, outcome}]}}``, oldest first as
       ``runs.list_runs``; a task with no run has ``[]``, an unknown slug
       is left out; no slugs or more than 200: 400""")
def get_runs(req):
    project = require_project(req.conn, req.params["project"], "runs")
    slugs = list(dict.fromkeys(
        s for s in (req.query.get("slugs") or "").split(",") if s))
    if not slugs:
        raise HTTPError(400, "runs needs task slugs (?slugs=a,b)",
                        field="slugs")
    if len(slugs) > MAX_SLUGS:
        raise HTTPError(400, "at most %d slugs per request" % MAX_SLUGS,
                        field="slugs")
    with db.read_tx(req.conn):
        ids = {r[0]: r[1] for r in req.conn.execute(
            "SELECT id, slug FROM tasks WHERE project = ? AND slug "
            + db.IN_IDS, (project, json.dumps(slugs)))}
        by = runs.runs_by_task(req.conn, project, list(ids)) if ids else {}
    return {"project": project,
            "runs": {slug: [{k: r[k] for k in FIELDS}
                            for r in by.get(tid, [])]
                     for tid, slug in ids.items()}}
