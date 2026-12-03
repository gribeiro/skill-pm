"""Where each open task of a project will go, for the board's cards
(card-route-chip; docs/spikes/mixed-model-routing.md 7 and build task 6).

One request for the whole board: the rules, models, project and squads are
read once (``routing.load``), the open tasks in one statement, and each
task's route and launch plan (``routing.decide``, ``routing.launch_plan``)
are worked out from them, so the number of statements does not grow with
the number of tasks. Programs are looked up with ``shutil.which`` only;
nothing is started.

``host``: the ``?host=`` given, else the project's PM's host (``pm pm
status``), else ``claude-code``; ``host_from`` says which (``query``,
``pm``, ``assumed``)."""

from pmtool import db, routing
from pmtool.routes import HTTPError, route


def _host(conn, project, given):
    if given:
        if given not in routing.HOSTS:
            raise HTTPError(400, "host must be one of %s"
                            % ", ".join(routing.HOSTS))
        return given, "query"
    from pmtool import hosts
    role = hosts.get_role(conn, project)
    if role and role.get("host") in routing.HOSTS:
        return role["host"], "pm"
    return "claude-code", "assumed"


def route_map(conn, project, host=None):
    """``{project, host, host_from, default_model, tasks: {slug: {model,
    by, why, default, launch}}}`` for every task of ``project`` that is not
    done. ``default``: the routed model is the project's worker model (the
    board shows no chip for it unless it can't start)."""
    if db.get_project(conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    host, source = _host(conn, project, host)
    ctx = routing.load(conn, project)
    rows = conn.execute(
        "SELECT slug, model, size, priority, squad, labels FROM tasks"
        " WHERE project = ? AND status != 'done'", (project,)).fetchall()
    tasks = {}
    for r in rows:
        t = {"slug": r["slug"], "model": r["model"], "size": r["size"],
             "priority": r["priority"], "squad": r["squad"],
             "labels": db._load_labels(r["labels"])}
        d = routing.decide(ctx, t)
        tasks[r["slug"]] = {
            "model": d["model"], "by": d["by"], "why": d["why"],
            "default": d["model"] == ctx["worker_model"],
            "launch": routing.launch_plan(ctx, d["model"], host, r["slug"])}
    return {"project": project, "host": host, "host_from": source,
            "default_model": ctx["worker_model"], "tasks": tasks}


@route("GET", "route-map/<project>", query="host=", doc="""where each open
       task goes, for the cards: ``{project, host, host_from (query, pm,
       assumed), default_model, tasks: {slug: {model, by, why, default,
       launch}}}`` (``launch`` as in ``pm route --sprint``); ``host``
       defaults to the PM's host, else claude-code""")
def get_route_map(req):
    return route_map(req.conn, req.params["project"],
                     req.query.get("host") or None)
