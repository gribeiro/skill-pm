"""``/api/insights/<project>/...``: the Insights store, read-only
(:mod:`pmtool.insights_store`; contract in ``docs/insights-store.md``).
The board page reads ``current`` on every poll; the writes come from the
tasks that build on this store (``POST .../run`` from
insights-analyst-run, the reaction routes from insights-reactions, ``POST
.../<insight>/ask`` from insights-dialogue). An unknown project, run or
insight -> 404, a bad key or limit -> 400."""

from pmtool import db, insights_store as st, lan_rules
from pmtool.routes import HTTPError, route


def _project(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    # A run whose process ended without reporting is settled by its next
    # reader, here (insights-analyst-run: pmtool.insights_run.reconcile).
    from pmtool import insights_ask_run, insights_run
    insights_run.reconcile(req.conn, p)
    # And a question whose session ended without an answer
    # (insights-dialogue: pmtool.insights_ask_run.reconcile).
    insights_ask_run.reconcile(req.conn, p, db_path=req.server.db_path)
    return p


def _read(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
    except ValueError as e:
        raise HTTPError(400, str(e)) from None


@route("GET", "insights/<project>/current", doc="""``pm insights show
       --json``: {project, run (the newest done run, or null), latest
       (the newest run in any state: the page's band when it is running
       or failed), insights: [{id, run, key, rank, headline, facts, why,
       change, trend, actions, receipts, provenance, created, state
       (open, dismissed, wrong), folded, acted, reactions, history}],
       counts}""")
@lan_rules.settles("insights_ask_again")
def get_current(req):
    p = _project(req)
    return _read(st.current, req.conn, p)


@route("GET", "insights/<project>/runs", query="limit=", doc="""``pm
       insights runs --json``: {project, runs: [{id, kind, sprint, state,
       reason, activity, sources, model, session, commit, cost_usd,
       turns, dropped, insights, by, started, ended}]}, newest first
       (limit default 20, at most 200)""")
@lan_rules.settles("insights_ask_again")
def get_runs(req):
    p = _project(req)
    raw = req.query.get("limit") or "20"
    if not raw.isdigit() or not 1 <= int(raw) <= 200:
        raise HTTPError(400, "limit must be 1 to 200", field="limit")
    return {"project": p, "runs": st.list_runs(req.conn, p,
                                               limit=int(raw))}


@route("GET", "insights/<project>/runs/<run>", doc="""``pm insights show
       RUN --json``: the payload of ``current`` for that run""")
@lan_rules.settles("insights_ask_again")
def get_run(req):
    p = _project(req)
    return _read(st.show, req.conn, p, run=req.params["run"])


@route("GET", "insights/<project>/history/<key>", doc="""``pm insights
       history KEY --json``: {project, key, insights: [{run, insight, at,
       rank, headline, state}]}, newest first""")
@lan_rules.settles("insights_ask_again")
def get_history(req):
    p = _project(req)
    return _read(st.history, req.conn, p, req.params["key"])
