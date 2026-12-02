"""``/api/requests``: Ask the PM (``pmtool.assistant``)."""

from pmtool import assistant, db, lan_rules, requests_store, text_mask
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
       phase, label, created, updated, cost_usd, tasks, ...}], settings,
       older: {count, need_you}} (``older``: the requests past the 50, and
       how many of them wait on your answer or failed)""")
@lan_rules.settles("assistant_nudge")
def list_requests(req):
    p = _project(req, req.query.get("project", ""))
    rows = [assistant.row(v) for v in assistant.list_views(
        req.conn, p, **_ctx(req))]
    return {"project": p, "requests": rows,
            "settings": assistant.settings(req.conn, p),
            "older": _older(req, p)}


# The phases the board's Requests button counts (requests.js attention()).
NEED_YOU = ("waiting", "failed")


def _older(req, p):
    """The requests the list leaves out, so the button's count covers every
    request, as the Inbox does. Read as they are (no reconcile): a run
    still going is not counted either way."""
    rest = requests_store.list_requests(req.conn, p)[assistant.LIST_LIMIT:]
    need = sum(1 for r in rest if assistant.view(
        req.conn, p, r["id"], reconcile_first=False,
        **_ctx(req))["phase"] in NEED_YOU)
    return {"count": len(rest), "need_you": need}


@route("POST", "requests", doc="""{project, body, assistant?, insight?}:
       file a request and start the PM assistant on it (unless
       ``assistant`` is false); ``insight``: the id of the Insights finding
       it asks about (pmtool/findings_followup.py; a bad one: 400); 201 +
       its view""")
@lan_rules.agent_action("assistant", started=lambda req, body: (
    req.body or {}).get("assistant", True) is not False)
def add_request(req):
    body = req.body
    p = _project(req, body.get("project", ""))
    text = body.get("body")
    if not isinstance(text, str) or not text.strip():
        raise HTTPError(400, "Write what you'd like the PM to do.",
                        field="body")
    insight = body.get("insight")
    if insight is not None:
        from pmtool import findings_followup
        try:
            insight = findings_followup.check_id(insight)
        except ValueError as e:
            raise HTTPError(400, str(e), field="insight") from None
    v = assistant.submit(req.conn, p, text, assistant=body.get(
        "assistant", True) is not False, writer=text_mask.USER,
        insight=insight, **_ctx(req))
    return 201, v, {}


@route("GET", "requests/<project>/<id>", doc="""one request: phase,
       label, activity, questions, result, tasks, failure, next, cost""")
@lan_rules.settles("assistant_nudge")
def get_request(req):
    p = _project(req, req.params["project"])
    return assistant.view(req.conn, p, _rid(req), **_ctx(req))


@route("POST", "requests/<project>/<id>/answers", doc="""{answers:
       [{selected: [label], other}], images?} for the pending questions;
       ``images``: ids of the request's drafts (``request:ID``, at most 6,
       in order), tied to the answer and named in the assistant's resume
       message; resumes the assistant; the view; 400 an image that isn't
       one of the request's drafts (nothing is answered)""")
@lan_rules.agent_action("assistant")
def post_answers(req):
    from pmtool import answer_images, images
    p, rid = _project(req, req.params["project"]), _rid(req)
    try:
        ids = answer_images.ids_of(req.body.get("images"))
    except ValueError as e:
        raise HTTPError(400, str(e), field="images") from None
    try:
        assistant.answer(req.conn, p, rid, req.body.get("answers"),
                         images=ids, **_ctx(req))
    except images.Refused as e:
        raise HTTPError(e.status, str(e), field="images") from None
    return assistant.view(req.conn, p, rid, reconcile_first=False,
                          **_ctx(req))


@route("POST", "requests/<project>/<id>/retry", doc="""start the
       assistant again on a failed request; the view""")
@lan_rules.agent_action("assistant")
def post_retry(req):
    p, rid = _project(req, req.params["project"]), _rid(req)
    assistant.retry(req.conn, p, rid, **_ctx(req))
    return assistant.view(req.conn, p, rid, reconcile_first=False,
                          **_ctx(req))


@route("POST", "requests/<project>/<id>/undo", doc="""drop the request's
       filed tasks still untouched in Backlog: {undo: {removed, kept},
       view}""")
@lan_rules.settles("assistant_nudge")
def post_undo(req):
    p, rid = _project(req, req.params["project"]), _rid(req)
    out = assistant.undo(req.conn, p, rid)
    return {"undo": out, "view": assistant.view(req.conn, p, rid,
                                                **_ctx(req))}
