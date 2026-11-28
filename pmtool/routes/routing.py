"""Model routing from the board (``pmtool.routing``, docs/routing.md): a
project's ordered rules (Settings > Models) and one task's routing
explanation (the task sheet's Model row). Rules are numbered from 1 in
order; ``<n>`` in a path is that number. Bad values -> 400, an unknown
project, task or rule -> 404."""

from pmtool import routing
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_task

RULE_FIELDS = routing.CONDITIONS + ("model",)


def _project(req):
    from pmtool import db
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    return p


def _fields(body, allowed):
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(allowed)))
    for k in routing.CONDITIONS:
        if k in body and not (isinstance(body[k], list) and all(
                isinstance(v, str) for v in body[k])):
            raise HTTPError(400, "field %r must be a list of strings" % k,
                            field=k)
    if "model" in body and not isinstance(body["model"], str):
        raise HTTPError(400, "field 'model' must be a string",
                        field="model")
    return body


def _listing(conn, project):
    ctx = routing.load(conn, project)
    rules = []
    for r in ctx["rules"]:
        r = dict(r)
        r["model_state"] = ("removed" if r["model"] not in ctx["models"]
                            else "ok" if ctx["models"][r["model"]]["enabled"]
                            else "off")
        rules.append(r)
    return {"project": project, "rules": rules,
            "default": ctx["worker_model"],
            "max_rules": routing.MAX_RULES}


@route("GET", "route-rules/<project>", doc="""``{project, rules: [{id,
       rule, labels, priorities, sizes, squads, model, model_state (ok,
       off, removed), text}], default, max_rules}``: the routing rules in
       order (first match wins), then ``default`` (the project's worker
       model)""")
def list_rules(req):
    return _listing(req.conn, _project(req))


@route("POST", "route-rules/<project>", doc="""{model, labels?,
       priorities?, sizes?, squads?, at?}: add a rule (at number ``at``,
       default last); needs a condition and an enabled registered model;
       201 + the listing""")
def add_rule(req):
    project = _project(req)
    body = _fields(req.body, RULE_FIELDS + ("at",))
    at = body.pop("at", None)
    if at is not None and (not isinstance(at, int) or isinstance(at, bool)):
        raise HTTPError(400, "field 'at' must be a rule number", field="at")
    if "model" not in body:
        raise HTTPError(400, "Choose a model", field="model")
    rule = routing.add_rule(req.conn, project, body.pop("model"),
                            position=at, **body)
    return 201, dict(_listing(req.conn, project), rule=rule), None


@route("POST", "route-rules/<project>/<n>", doc="""{model?, labels?,
       priorities?, sizes?, squads?}: change rule ``n`` (a condition sent as
       [] is dropped); the listing""")
def update_rule(req):
    project = _project(req)
    body = _fields(req.body, RULE_FIELDS)
    if not body:
        raise HTTPError(400, "no fields to update")
    rule = routing.update_rule(req.conn, project, req.params["n"], **body)
    return dict(_listing(req.conn, project), rule=rule)


@route("DELETE", "route-rules/<project>/<n>", doc="""remove rule ``n``
       (the later ones move up); the listing""")
def remove_rule(req):
    project = _project(req)
    rule = routing.remove_rule(req.conn, project, req.params["n"])
    return dict(_listing(req.conn, project), removed=rule)


@route("POST", "route-rules/<project>/<n>/move", doc="""{to: N} or {by: -1
       | 1}: move rule ``n``; the listing""")
def move_rule(req):
    project = _project(req)
    body = _fields(req.body, ("to", "by"))
    to, by = body.get("to"), body.get("by")
    if (to is None) == (by is None):
        raise HTTPError(400, "send one of to (a rule number) or by (-1 or "
                        "1)")
    for v in (to, by):
        if v is not None and (not isinstance(v, int) or isinstance(v, bool)):
            raise HTTPError(400, "to and by must be integers")
    if by is not None and by not in (-1, 1):
        raise HTTPError(400, "by must be -1 or 1")
    rule = routing.move_rule(req.conn, project, req.params["n"], to=to,
                             by=by)
    return dict(_listing(req.conn, project), rule=rule)


@route("GET", "route/<project>/<slug>", query="host=", doc="""``pm route
       SLUG --json`` for the board: ``{slug, model, by (task, rule, squad,
       project), rule, why, warnings, checks, default, task_model, size,
       suggested_size, worker, hosts: {claude-code, codex, antigravity},
       host}``; ``host`` defaults to none (the board is not a host)""")
def route_task(req):
    project = req.params["project"]
    t = require_task(req.conn, project, req.params["slug"])
    host = req.query.get("host") or None
    if host is not None and host not in routing.HOSTS:
        raise HTTPError(400, "host must be one of %s"
                        % ", ".join(routing.HOSTS))
    return routing.route_task(req.conn, project, t, host=host)

