"""``/api/insights/findings``: the Insights findings
(:func:`pmtool.findings.findings`, the same payload as ``pm insights
--json``). Read-only."""

from pmtool import findings
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project


@route("GET", "insights/findings", query="project=&window=&all=", doc="""the
       Insights findings (``findings.findings``, as ``pm insights --json``):
       {project, generated, window: {kind, sprints, since, label},
       questions: [{id, title, findings}], findings: [{id, kind, question,
       sentence, claim, detail, severity, rank, score, evidence: {tasks, kb,
       triage, requests, squads, sprints, counts, trail}, action,
       followup}], more: {question: n}, notes: [{question, text}]};
       ``window`` is ``sprint``, a number of sprints (default 3) or
       ``all``; at most 5 findings per question (``more`` counts the rest)
       unless ``all=1``; a bad window or ``all``: 400, an unknown project:
       404""")
def get_findings(req):
    project = require_project(req.conn, req.query.get("project"),
                              "insights/findings")
    try:
        window = findings.parse_window(req.query.get("window") or None)
    except ValueError as e:
        raise HTTPError(400, str(e), field="window") from None
    every = req.query.get("all") or "0"
    if every not in ("0", "1"):
        raise HTTPError(400, "all must be 0 or 1", field="all")
    cap = None if every == "1" else findings.MAX_PER_QUESTION
    try:
        return findings.findings(req.conn, project, window=window, cap=cap)
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
