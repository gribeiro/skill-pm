"""Moving roadmap goals from the board, with their sprints
(:mod:`pmtool.roadmap_order`; docs/roadmap.md, section 15): the preview
and the undo. The move itself is ``POST /api/roadmap/<project>/items/<id>
/move`` (``routes/roadmap.py``), which takes the same body. The board
writes as you; nothing here is open to an agent (they don't call the
board's API)."""

from pmtool import db, roadmap as rm, roadmap_order
from pmtool.routes import HTTPError, route

WHERE = ("to", "by", "top", "before", "after")


def where(body):
    """The move's target from a request body: exactly one of ``{to: N}``,
    ``{by: -1|1}``, ``{top: true}``, ``{before: ID}``, ``{after: ID}``."""
    if not isinstance(body, dict):
        raise HTTPError(400, "send a JSON object")
    unknown = sorted(set(body) - set(WHERE))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(WHERE)))
    out = {}
    for k in ("to", "by", "before", "after"):
        v = body.get(k)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, int):
            raise HTTPError(400, "field %r must be a whole number" % k,
                            field=k)
        out["by_step" if k == "by" else k] = v
    if "by_step" in out and out["by_step"] not in (-1, 1):
        raise HTTPError(400, "by must be -1 or 1", field="by")
    top = body.get("top")
    if top is not None and not isinstance(top, bool):
        raise HTTPError(400, "field 'top' must be true", field="top")
    if top:
        out["top"] = True
    if len(out) != 1:
        raise HTTPError(400, "send one of to (a position), by (-1 or 1), "
                        "top (true), before (a goal id) or after (a goal "
                        "id)")
    return out


def _project(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    return p


def run(req, fn, *args, **kw):
    """``fn`` as you; Refused -> 403, a lost race -> 409."""
    try:
        return fn(req.conn, *args, by=rm.YOU, **kw)
    except rm.Refused as e:
        raise HTTPError(403, str(e)) from None
    except db.Conflict as e:
        raise HTTPError(409, str(e)) from None


@route("POST", "roadmap/<project>/items/<id>/move/preview", doc="""the
       move's body ({to}, {by}, {top: true}, {before: ID} or {after: ID}):
       what the move would do, written nowhere: {move: {item, changed,
       dry_run: true, from, to, goals, order_before, order_after,
       sprints_before, sprints_after, next_sprint_before, next_sprint,
       pairs: [{first, then, text, dependencies, note}], warnings: [{kind,
       sprint, builds_on, tasks, text}], ahead_of, behind}}""")
def preview_move(req):
    p = _project(req)
    mv = run(req, roadmap_order.move, p, req.params["id"], dry_run=True,
             **where(req.body))
    return {"move": mv}


@route("POST", "roadmap/<project>/moves/undo", doc="""{event?} (the
       move's event id, from its response; refused when a later move
       happened): put back the order from before the latest move, refused
       with what changed when anything changed the order since; {move,
       item, roadmap}""")
def undo_move(req):
    p = _project(req)
    body = req.body if isinstance(req.body, dict) else {}
    unknown = sorted(set(body) - {"event", "dry_run"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: event, "
                        "dry_run)" % ", ".join(unknown))
    ev = body.get("event")
    if ev is not None and (isinstance(ev, bool) or not isinstance(ev, int)):
        raise HTTPError(400, "field 'event' must be an event id",
                        field="event")
    mv = run(req, roadmap_order.undo, p, event=ev,
             dry_run=bool(body.get("dry_run")))
    return {"move": mv, "item": mv["item"],
            "roadmap": rm.view(req.conn, p)}
