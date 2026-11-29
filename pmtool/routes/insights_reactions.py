"""``/api/insights/<project>/<insight>/...``: what you do about an insight
from the board (:mod:`pmtool.insights_reactions`; contract in
``docs/insights-store.md``, section 12). The board writes as you (the
user): text is stored as typed (the page checks it with ``POST
/api/secret-check`` first), event data is masked. The PM records what it
did with ``pm task add --insight-run`` or ``pm insights act``, never this
API. Every write returns ``{insight (folded, as in GET .../current),
...}``. Bad values -> 400, a reaction the caller may not make -> 403, an
unknown project, insight or action -> 404, a race -> 409."""

from pmtool import db, insights_reactions as ir, insights_store as st, \
    text_mask
from pmtool.routes import HTTPError, route

REACT_FIELDS = ("kind", "text")
ACT_FIELDS = ("ref", "slug", "title", "detail", "priority", "labels",
              "sprint", "summary", "body", "tags", "goal", "rationale",
              "field", "value")


def _project(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    return p


def _insight(req, p):
    raw = req.params["insight"]
    if not raw.isdigit():
        raise HTTPError(404, "no insight %r" % raw)
    try:
        return st.get_insight(req.conn, p, int(raw))["id"]
    except (KeyError, ValueError) as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None


def _action(req):
    raw = req.params["n"]
    if not raw.isdigit():
        raise HTTPError(404, "no action %r" % raw)
    return int(raw)


def _do(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except st.Refused as e:
        raise HTTPError(403, str(e)) from None
    except db.Conflict as e:
        raise HTTPError(409, str(e)) from None


def _fields(body, allowed):
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(allowed)))
    return body


@route("POST", "insights/<project>/<insight>/react", doc="""{kind:
       dismissed|wrong|undo, text}: dismiss (a reason), mark wrong (what is
       wrong: appended to the knowledge base page analyst-corrections) or
       undo either (its correction removed; what was done from it stays);
       {insight, corrections: {slug, added|removed} or null, kept: [the
       actions taken, which undo leaves]}""")
def post_react(req):
    p = _project(req)
    iid = _insight(req, p)
    body = _fields(req.body, REACT_FIELDS)
    kind = body.get("kind")
    if kind not in ir.REACTIONS:
        raise HTTPError(400, "kind must be one of %s" % ", ".join(
            ir.REACTIONS), field="kind")
    text = body.get("text", "")
    if not isinstance(text, str):
        raise HTTPError(400, "text must be a string", field="text")
    try:
        return _do(ir.react, req.conn, p, iid, kind, text, by=st.YOU,
                   writer=text_mask.USER, host="board")
    except ValueError as e:
        if isinstance(e, st.Refused):
            raise
        raise HTTPError(400, str(e), field="text") from None


@route("GET", "insights/<project>/<insight>/actions/<n>", doc="""what
       action N's dialog opens with (N: the action's 0-based index, as in
       the insight's actions; the CLI's N counts from 1): {insight, action, kind (file_task,
       convention, goal, setting), label, fields} (file_task: {slug,
       title, detail, priority, labels, sprint}; convention: {slug, title,
       summary, body, tags}; goal: {title, goal, rationale}; setting:
       {field, value, href})""")
def get_draft(req):
    p = _project(req)
    iid = _insight(req, p)
    try:
        return ir.draft(req.conn, p, iid, _action(req))
    except ValueError as e:
        raise HTTPError(404, str(e)) from None


@route("POST", "insights/<project>/<insight>/actions/<n>", doc="""take
       action N, with the dialog's fields (those of GET; any left out keep
       the draft's), or {ref} to link what exists (a task or knowledge base
       slug, a roadmap goal id, a setting name): files the task (source
       local-board), adds the convention page or proposes the goal as
       you, or records the setting (pm doesn't change it: the page links
       to it); 201 + {insight, made: the follow-up ({kind: task, slug,
       status}, {kind: kb, slug, exists}, {kind: goal, id, state}, {kind:
       setting, name, href, ...})}""")
def post_act(req):
    p = _project(req)
    iid = _insight(req, p)
    n = _action(req)
    body = dict(_fields(req.body, ACT_FIELDS))
    ref = body.pop("ref", None)
    try:
        out = _do(ir.act, req.conn, p, iid, n, by=st.YOU,
                  writer=text_mask.USER, ref=ref, host="board",
                  source="local-board", **body)
    except (KeyError, ValueError) as e:
        if isinstance(e, st.Refused):
            raise
        status = 404 if isinstance(e, KeyError) else 400
        raise HTTPError(status, e.args[0] if e.args else str(e)) from None
    return 201, out, None
