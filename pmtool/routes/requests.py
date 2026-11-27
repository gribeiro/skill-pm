"""``/api/requests``: Ask the PM (``pmtool.assistant``)."""

from pmtool import assistant, db, text_mask
from pmtool.routes import HTTPError, route


def _ctx(req):
    return {"hint": req.server.repo_hint, "db_path": req.server.db_path}


def _project(req, name):
    if not name or db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name, field="project")
    return name


def _rid(req):
    try:
        n = int(req.params["id"])
    except ValueError:
        raise HTTPError(404, "no request %r" % req.params["id"]) from None
    return n


@route("GET", "requests", query="project=", doc="""the project's requests,
       newest first (at most 50): {project, requests: [{id, body, status,
       phase, label, created, updated, cost_usd, tasks, ...}], settings}""")
def list_requests(req):
    p = _project(req, req.query.get("project", ""))
    rows = [assistant.row(v) for v in assistant.list_views(
        req.conn, p, **_ctx(req))]
    return {"project": p, "requests": rows,
            "settings": assistant.settings(req.conn, p)}


@route("POST", "requests", doc="""{project, body, assistant?}: file a
       request and start the PM assistant on it (unless ``assistant`` is
       false); 201 + its view""")
def add_request(req):
    body = req.body
    p = _project(req, body.get("project", ""))
    text = body.get("body")
    if not isinstance(text, str) or not text.strip():
        raise HTTPError(400, "Write what you'd like the PM to do.",
                        field="body")
    v = assistant.submit(req.conn, p, text, assistant=body.get(
        "assistant", True) is not False, writer=text_mask.USER, **_ctx(req))
    return 201, v, {}


@route("GET", "requests/<project>/<id>", doc="""one request: phase,
       label, activity, questions, result, tasks, failure, next, cost""")
def get_request(req):
    p = _project(req, req.params["project"])
    return assistant.view(req.conn, p, _rid(req), **_ctx(req))


@route("POST", "requests/<project>/<id>/answers", doc="""{answers:
       [{selected: [label], other}]} for the pending questions; resumes
       the assistant; the view""")
def post_answers(req):
    p, rid = _project(req, req.params["project"]), _rid(req)
    assistant.answer(req.conn, p, rid, req.body.get("answers"), **_ctx(req))
    return assistant.view(req.conn, p, rid, reconcile_first=False,
                          **_ctx(req))


@route("POST", "requests/<project>/<id>/retry", doc="""start the
       assistant again on a failed request; the view""")
def post_retry(req):
    p, rid = _project(req, req.params["project"]), _rid(req)
    assistant.retry(req.conn, p, rid, **_ctx(req))
    return assistant.view(req.conn, p, rid, reconcile_first=False,
                          **_ctx(req))


@route("POST", "requests/<project>/<id>/undo", doc="""drop the request's
       filed tasks still untouched in Backlog: {undo: {removed, kept},
       view}""")
def post_undo(req):
    p, rid = _project(req, req.params["project"]), _rid(req)
    out = assistant.undo(req.conn, p, rid)
    return {"undo": out, "view": assistant.view(req.conn, p, rid,
                                                **_ctx(req))}
