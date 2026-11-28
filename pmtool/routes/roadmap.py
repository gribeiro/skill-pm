"""``/api/roadmap/<project>``: the roadmap from the board
(:mod:`pmtool.roadmap`; contract in ``docs/roadmap.md``). The board writes
as you (the user): text is stored as typed (the page checks it with
``POST /api/secret-check`` first), event data is masked. Approving is
yours alone, so it is here; the product owner run and the PM write
through ``pm roadmap``, never this API. Every write returns ``{<what
changed>, roadmap}`` with the whole roadmap (``GET``'s body). Bad values
-> 400, an unknown project or item -> 404, a write that lost a race ->
409."""

from pmtool import db, roadmap as rm, text_mask
from pmtool.routes import HTTPError, route

ITEM_FIELDS = ("title", "goal", "rationale")


def _project(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    return p


def _fields(body, allowed):
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(allowed)))
    for k in ITEM_FIELDS + ("vision", "body"):
        if k in body and not isinstance(body[k], str):
            raise HTTPError(400, "field %r must be a string" % k, field=k)
    return body


def _int(body, key):
    v = body.get(key)
    if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
        raise HTTPError(400, "field %r must be a whole number" % key,
                        field=key)
    return v


def _do(req, project, key, fn, *args, **kw):
    try:
        out = fn(req.conn, project, *args, **kw)
    except rm.Refused as e:
        raise HTTPError(403, str(e)) from None
    except db.Conflict as e:
        raise HTTPError(409, str(e)) from None
    return {key: out, "roadmap": rm.view(req.conn, project)}


def _ids(body):
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids or not all(
            isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise HTTPError(400, "field 'ids' must be a list of item ids",
                        field="ids")
    return ids


@route("GET", "roadmap/<project>", doc="""``pm roadmap show --json``:
       ``{project, vision, vision_updated, messages: [{id, author (you,
       owner), kind (text, questions, answers), body, data, created}],
       questions (the round waiting on you, or null), items: [{id,
       position, title, goal, rationale, proposed_by, edited_by, state
       (proposed, approved, planned, removed), sprint, sprint_status,
       tasks (the slugs filed for it with pm task add --roadmap ID),
       task_count, approved_at, planned_at, created, updated}], counts,
       created, updated, run}`` (``run``: the product owner run's
       state, docs/roadmap.md section 13)""")
def get_roadmap(req):
    from pmtool import roadmap_run
    p = _project(req)
    v = rm.view(req.conn, p)
    v["run"] = roadmap_run.state(req.conn, p, hint=req.server.repo_hint,
                                 db_path=req.server.db_path)
    return v


@route("PUT", "roadmap/<project>/vision", doc="""{vision}: set the vision
       ("" clears it); the roadmap""")
def put_vision(req):
    p = _project(req)
    body = _fields(req.body, ("vision",))
    if "vision" not in body:
        raise HTTPError(400, "Write the vision.", field="vision")
    rm.set_vision(req.conn, p, body["vision"], by=rm.YOU,
                  writer=text_mask.USER)
    return rm.view(req.conn, p)


@route("POST", "roadmap/<project>/messages", doc="""{body}: your message
       in the dialogue; 201 + {message, roadmap}""")
def post_message(req):
    p = _project(req)
    body = _fields(req.body, ("body",))
    if not (body.get("body") or "").strip():
        raise HTTPError(400, "Write a message.", field="body")
    return 201, _do(req, p, "message", rm.say, body["body"], by=rm.YOU,
                    writer=text_mask.USER), None


@route("POST", "roadmap/<project>/answers", doc="""{answers: [{selected:
       [label], other}]}, one per pending question; 201 + {message,
       roadmap}""")
def post_answers(req):
    p = _project(req)
    body = _fields(req.body, ("answers",))
    return 201, _do(req, p, "message", rm.answer, body.get("answers"),
                    by=rm.YOU, writer=text_mask.USER), None


@route("POST", "roadmap/<project>/items", doc="""{title, goal?,
       rationale?, at?}: propose a goal (last, or at position ``at``);
       201 + {item, roadmap}""")
def add_item(req):
    p = _project(req)
    body = _fields(req.body, ITEM_FIELDS + ("at",))
    if not (body.get("title") or "").strip():
        raise HTTPError(400, "Give the goal a title.", field="title")
    return 201, _do(req, p, "item", rm.add_item, body["title"],
                    goal=body.get("goal", ""),
                    rationale=body.get("rationale", ""), by=rm.YOU,
                    writer=text_mask.USER, at=_int(body, "at")), None


@route("POST", "roadmap/<project>/items/<id>", doc="""{title?, goal?,
       rationale?}: change a proposed or approved goal (it stays
       approved); {item, roadmap}""")
def update_item(req):
    p = _project(req)
    body = _fields(req.body, ITEM_FIELDS)
    if not body:
        raise HTTPError(400, "no fields to update")
    return _do(req, p, "item", rm.update_item, req.params["id"], by=rm.YOU,
               writer=text_mask.USER, **body)


@route("POST", "roadmap/<project>/items/<id>/move", doc="""{to: N} or
       {by: -1 | 1}: reorder a goal; {item, roadmap}""")
def move_item(req):
    p = _project(req)
    body = _fields(req.body, ("to", "by"))
    to, by = _int(body, "to"), _int(body, "by")
    if (to is None) == (by is None):
        raise HTTPError(400, "send one of to (a position) or by (-1 or 1)")
    if by is not None and by not in (-1, 1):
        raise HTTPError(400, "by must be -1 or 1", field="by")
    return _do(req, p, "item", rm.move_item, req.params["id"], to=to,
               by_step=by, by=rm.YOU)


@route("DELETE", "roadmap/<project>/items/<id>", doc="""remove a proposed
       or approved goal (kept as removed; restorable); {item, roadmap}""")
def remove_item(req):
    p = _project(req)
    return _do(req, p, "item", rm.remove_item, req.params["id"], by=rm.YOU)


@route("POST", "roadmap/<project>/items/<id>/restore", doc="""{}: a
       removed goal back as proposed, last; {item, roadmap}""")
def restore_item(req):
    p = _project(req)
    _fields(req.body, ())
    return _do(req, p, "item", rm.restore_item, req.params["id"], by=rm.YOU)


@route("POST", "roadmap/<project>/approve", doc="""{ids: [N, ...]}:
       approve goals (all or none); {items, roadmap}""")
def approve(req):
    p = _project(req)
    body = _fields(req.body, ("ids",))
    return _do(req, p, "items", rm.approve, _ids(body), by=rm.YOU)


@route("POST", "roadmap/<project>/unapprove", doc="""{ids: [N, ...]}:
       take approvals back (to proposed; all or none); {items,
       roadmap}""")
def unapprove(req):
    p = _project(req)
    body = _fields(req.body, ("ids",))
    return _do(req, p, "items", rm.unapprove, _ids(body), by=rm.YOU)
