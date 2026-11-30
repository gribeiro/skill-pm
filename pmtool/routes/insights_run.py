"""``/api/insights/<project>/run``: start the Insights analyst from the
board (its Look again and Write insights now buttons; Try again after a
failure), and read the launcher's side of the latest run
(:mod:`pmtool.insights_run`; docs/insights-store.md, section 13). The
board writes as you."""

from pmtool import db, insights_run, insights_store as st, lan_rules
from pmtool.routes import HTTPError, route


def _project(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    return p


@route("POST", "insights/<project>/run", doc="""{} (optional {sprint}):
       start the analyst, as you: 202 + {run (the store's run: state
       running, or failed with its reason when it could not start),
       launch: {session, log, max_turns, budget_usd, model}}; 409 while a
       run is running (or another pm is starting one), 400 when the
       assistant is off""")
@lan_rules.agent_action("insights_run")
def post_run(req):
    p = _project(req)
    body = req.body if isinstance(req.body, dict) else {}
    unknown = sorted(set(body) - {"sprint"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: sprint)"
                        % ", ".join(unknown))
    sprint = body.get("sprint")
    if sprint is not None and not isinstance(sprint, str):
        raise HTTPError(400, "sprint must be a sprint's name", field="sprint")
    try:
        r = insights_run.start(req.conn, p, kind="manual", sprint=sprint,
                               by=st.YOU, hint=req.server.repo_hint,
                               db_path=req.server.db_path)
    except st.Refused as e:
        raise HTTPError(403, str(e)) from None
    except db.Conflict as e:
        raise HTTPError(409, str(e)) from None
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
    except ValueError as e:
        raise HTTPError(400, str(e)) from None
    return 202, {"run": r, "launch": insights_run._public(
        insights_run.launch_info(p, r["id"]))}, None


@route("GET", "insights/<project>/run", doc="""the latest run, settled
       first: {latest (the store's run, or null), launch: {session, log,
       max_turns, budget_usd, model} or null}""")
def get_run(req):
    p = _project(req)
    return insights_run.state(req.conn, p)
