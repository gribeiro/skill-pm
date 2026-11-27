"""Triage routes for the board's Triage page (:mod:`pmtool.triage`).
Writes get the server's standard guards (the Origin check and a JSON
object body); the board acts as ``you`` (items it files have source
``you``, decisions are recorded with ``by: "you"``)."""

from pmtool import cli, text_mask, triage
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project

BY = "you"


def _text(body, key, required=False):
    v = body.get(key)
    if v is None:
        if required:
            raise HTTPError(400, "field %r is required" % key, field=key)
        return None
    if not isinstance(v, str):
        raise HTTPError(400, "field %r must be a string" % key, field=key)
    v = v.strip()
    if required and not v:
        raise HTTPError(400, "field %r is required" % key, field=key)
    return v


def _labels(body):
    v = body.get("labels")
    if v is None or isinstance(v, str):
        return v
    if not isinstance(v, list):
        raise HTTPError(400, "field 'labels' must be a list of strings",
                        field="labels")
    return v


def _call(field, fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except ValueError as e:
        raise HTTPError(400, cli._err_text(e), field=field) from None


def _view(conn, project, status):
    sp = triage.next_sprint(conn, project)
    return {"project": project, "status": status,
            "items": triage.list_items(conn, project, status),
            "counts": triage.counts(conn, project),
            "next_sprint": sp["name"] if sp else None}


@route("GET", "triage/<project>", query="status=", doc="""the project's
       triage items: ``status`` new (default), snoozed, accepted, declined,
       duplicate or all. ``{project, status, items, counts: {new, ...},
       next_sprint}`` (``next_sprint``: the first planned sprint, or null)""")
def list_items(req):
    project = require_project(req.conn, req.params["project"], "triage")
    status = req.query.get("status") or "new"
    if status != "all" and status not in triage.STATUSES:
        raise HTTPError(400, "status must be one of %s, all"
                        % ", ".join(triage.STATUSES), field="status")
    return _view(req.conn, project, status)


@route("GET", "triage/<project>/<id>", doc="one triage item")
def get_item(req):
    project = require_project(req.conn, req.params["project"], "triage")
    return _call("id", triage.get_item, req.conn, project, req.params["id"])


@route("POST", "triage/<project>", doc="""{title, detail, from?, labels?,
       priority?}: file a finding as ``you``; 201 and the item. Bad values:
       400 with ``field``""")
def add_item(req):
    project = require_project(req.conn, req.params["project"], "triage")
    b = req.body
    frm = _text(b, "from") or None
    if frm:
        try:
            triage._task(req.conn, project, frm)
        except KeyError as e:
            raise HTTPError(400, cli._err_text(e), field="from") from None
    item = _call("title", triage.add_item, req.conn, project,
                 _text(b, "title", True) or "", _text(b, "detail") or "",
                 source="you", from_task=frm, labels=_labels(b),
                 priority=_text(b, "priority") or None,
                 writer=text_mask.USER)
    return 201, item, {}


def _item_action(req):
    project = require_project(req.conn, req.params["project"], "triage")
    # 404 for an unknown item before the body is looked at.
    try:
        triage.get_item(req.conn, project, req.params["id"])
    except ValueError as e:
        raise HTTPError(400, cli._err_text(e), field="id") from None
    return project


@route("POST", "triage/<project>/<id>/accept", doc="""{title?, detail?,
       slug?, priority?, sprint?, labels?, parent?}: make a backlog task
       from the item (sprint: none unless given; labels get ``triaged``).
       ``{item, task}``; bad values: 400 with ``field``""")
def accept(req):
    project, b = _item_action(req), req.body
    fields = {k: _text(b, k) for k in ("title", "detail", "slug", "priority",
                                       "sprint", "parent")}
    for k in ("slug", "priority", "sprint", "parent"):
        fields[k] = fields[k] or None
    labels = _labels(b)
    conn = req.conn
    if fields["parent"]:
        from pmtool import relations
        try:
            relations.check_parent(conn, project, None, fields["parent"])
        except (KeyError, ValueError) as e:
            raise HTTPError(400, cli._err_text(e), field="parent") from None
    if fields["sprint"]:
        from pmtool import db
        try:
            db._check_task_sprint(conn, project, fields["sprint"])
        except (KeyError, ValueError) as e:
            raise HTTPError(400, cli._err_text(e), field="sprint") from None
    try:
        return triage.accept(conn, project, req.params["id"], labels=labels,
                             by=BY, writer=text_mask.USER, **fields)
    except ValueError as e:
        msg = cli._err_text(e)
        field = ("slug" if "slug" in msg or "already exists" in msg else
                 "title" if "title" in msg else
                 "labels" if "label" in msg else
                 "priority" if "priority" in msg else "id")
        raise HTTPError(400, msg, field=field) from None


@route("POST", "triage/<project>/<id>/decline", doc="""{reason}: decline
       the item (a reason is required); returns the item""")
def decline(req):
    project = _item_action(req)
    return _call("reason", triage.decline, req.conn, project,
                 req.params["id"], _text(req.body, "reason") or "", by=BY,
                 writer=text_mask.USER)


@route("POST", "triage/<project>/<id>/duplicate", doc="""{task}: mark the
       item a duplicate of a task (its detail is added to an open task as
       a comment). ``{item, task, comment}``; unknown task: 400""")
def duplicate(req):
    project = _item_action(req)
    slug = _text(req.body, "task", True)
    try:
        triage._task(req.conn, project, slug)
    except KeyError as e:
        raise HTTPError(400, cli._err_text(e), field="task") from None
    return _call("task", triage.duplicate, req.conn, project,
                 req.params["id"], slug, by=BY, writer=text_mask.USER)


@route("POST", "triage/<project>/<id>/snooze", doc="""{until}: a UTC time,
       a date, ``tomorrow``, a duration (``4h``) or ``next-sprint``;
       returns the item""")
def snooze(req):
    project = _item_action(req)
    return _call("until", triage.snooze, req.conn, project, req.params["id"],
                 _text(req.body, "until", True), by=BY)


@route("POST", "triage/<project>/<id>/reopen", doc="""put a declined,
       duplicate or snoozed item back to new; returns the item""")
def reopen(req):
    project = _item_action(req)
    return _call("id", triage.reopen, req.conn, project, req.params["id"],
                 by=BY)
