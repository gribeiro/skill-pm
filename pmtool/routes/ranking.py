"""The manual order route (:mod:`pmtool.ranking`): the board's drags,
Alt+arrows and "Move to top/bottom" place a card with one request. Writes
get the server's standard guards (the Origin check and a JSON object
body); events carry ``source: "local-board"``."""

from pmtool import archive, cli, db, ranking
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_task
from pmtool.routes.tasks import apply_edit, finished_spike

POSITIONS = ("before", "after", "top", "bottom")
FIELDS = POSITIONS + ("status", "group")


def _check(body):
    unknown = sorted(set(body) - set(FIELDS))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(FIELDS)))
    for k in ("before", "after", "status"):
        if k in body and (not isinstance(body[k], str) or not body[k]):
            raise HTTPError(400, "field %r must be a non-empty string" % k,
                            field=k)
    for k in ("top", "bottom"):
        if k in body and not isinstance(body[k], bool):
            raise HTTPError(400, "field %r must be true or false" % k,
                            field=k)
    group = body.get("group", [])
    if not isinstance(group, list) or not all(
            isinstance(x, str) and x for x in group):
        raise HTTPError(400, "field 'group' must be a list of slugs",
                        field="group")
    picked = [k for k in POSITIONS if body.get(k) not in (None, False)]
    if len(picked) != 1:
        raise HTTPError(400, "give exactly one of before, after, top or "
                        "bottom")
    if "status" in body and body["status"] not in db.STATUSES:
        raise HTTPError(400, "invalid status %r; expected one of: %s"
                        % (body["status"], ", ".join(db.STATUSES)),
                        field="status")
    return picked[0], group


@route("POST", "tasks/<project>/<slug>/rank", doc="""{before|after: SLUG,
       top|bottom: true, status?, group?}: place the task in the manual
       order (``top``/``bottom``: of its lane); ``status`` moves it to that
       lane first, so a drag to a position in another lane is one request;
       ``group`` (slugs) follow it in that order (a multi-card drag).
       Unknown task -> 404; bad position -> 400 with ``field``. Returns
       ``{tasks, moved, rebalanced}``, plus ``kb_spike`` (a list, as ``pm
       task move --json``'s) when spikes were moved to done""")
def rank_task(req):
    project, slug, body = req.params["project"], req.params["slug"], req.body
    conn = req.conn
    where, group = _check(body)
    slugs = [require_task(conn, project, slug)["slug"]]
    for s in group:
        t = db.get_task(conn, project, db.slugify(s))
        if t is None:
            raise HTTPError(400, "no task %r in project %r" % (s, project),
                            field="group")
        slugs.append(t["slug"])
    other = body.get(where) if where in ("before", "after") else None
    if other is not None:
        o = db.get_task(conn, project, db.slugify(other))
        if o is None:
            raise HTTPError(400, "no task %r in project %r"
                            % (other, project), field=where)
        if o["slug"] in slugs:
            raise HTTPError(400, "a task can't be placed next to itself",
                            field=where)
    if len(set(slugs)) != len(slugs):
        raise HTTPError(400, "a task is listed twice", field="group")
    status = body.get("status")
    finished = []
    if status is not None:
        for s in slugs:
            was = db.get_task(conn, project, s)["status"]
            if was != status:
                finished.append((apply_edit(conn, project, s,
                                            {"status": status}), was))
    kw = {where: other if other is not None else True}
    try:
        out = ranking.move(conn, project, slugs, source="local-board", **kw)
    except (KeyError, ValueError) as e:
        raise HTTPError(400, cli._err_text(e), field=where) from None
    archive.mark(conn, out["tasks"])
    # Spikes dragged to Done save their pages, after the move succeeded.
    saved = [finished_spike(req, project, t, was).get("kb_spike")
             for t, was in finished]
    if any(saved):
        out["kb_spike"] = [r for r in saved if r]
    return out
