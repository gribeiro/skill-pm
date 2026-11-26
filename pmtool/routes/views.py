"""Saved views and favourites for the board (:mod:`pmtool.views`).

Writes get the server's standard guards (the Origin check and a JSON
object body; DELETE takes none). A bad name or definition is a 400 with
``field``; an unknown project, view, task or favourite a 404. The built-in
views (All tasks, Needs me, Running now, Recently done) live in the board's
code (``static/views.js``), not here, and their names can't be taken.
"""

from pmtool import db, views
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project


def _project(req):
    return require_project(req.conn, req.params["project"], "views")


def _view_id(req):
    try:
        return int(req.params["id"])
    except ValueError:
        raise HTTPError(404, "no view %r" % req.params["id"]) from None


def _fields(body, allowed):
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(allowed)))


def _bad(e, field):
    raise HTTPError(400, str(e), field=field) from None


def _position(body):
    pos = body.get("position")
    if pos is not None and (isinstance(pos, bool) or not isinstance(pos, int)):
        raise HTTPError(400, "position must be an integer", field="position")
    return pos


def _write(fn, *args, **kw):
    """Call a views.py writer; its ValueError names the field it was about."""
    try:
        return fn(*args, **kw)
    except ValueError as e:
        text = str(e)
        field = "name" if ("view name" in text or "named" in text
                           or "built-in" in text) else "definition"
        _bad(e, field)


@route("GET", "views/<project>", doc="""the project's saved views by
       position: {project, views: [{id, name, definition, position, created,
       updated}], builtin: the built-in views' names}""")
def list_views(req):
    project = _project(req)
    return {"project": project, "views": views.list_views(req.conn, project),
            "builtin": list(views.BUILTIN_NAMES)}


@route("POST", "views/<project>", doc="""{name, definition, position?}:
       save a view (definition keys: ``views.VIEW_KEYS``); 201 + the view.
       A taken or built-in name -> 400 with ``field: "name"``""")
def add_view(req):
    project = _project(req)
    _fields(req.body, ("name", "definition", "position"))
    v = _write(views.add_view, req.conn, project, req.body.get("name"),
               req.body.get("definition", {}), position=_position(req.body))
    return 201, v, {}


@route("PUT", "views/<project>/order", doc="""{ids: [view id, ...]}: put
       the views in this order (positions 1..n); {project, views}""")
def order_views(req):
    project = _project(req)
    _fields(req.body, ("ids",))
    ids = req.body.get("ids")
    if not isinstance(ids, list):
        raise HTTPError(400, "ids must be a list of view ids", field="ids")
    try:
        out = views.reorder_views(req.conn, project, ids)
    except ValueError as e:
        _bad(e, "ids")
    return {"project": project, "views": out}


@route("PUT", "views/<project>/<id>", doc="""{name?, definition?,
       position?}: change a saved view (left out: kept); the view""")
def update_view(req):
    project = _project(req)
    _fields(req.body, ("name", "definition", "position"))
    if "definition" in req.body and req.body["definition"] is None:
        raise HTTPError(400, "definition must be a JSON object",
                        field="definition")
    return _write(views.update_view, req.conn, project, _view_id(req),
                  name=req.body.get("name"),
                  definition=req.body.get("definition"),
                  position=_position(req.body))


@route("DELETE", "views/<project>/<id>", doc="""delete a saved view and
       its favourite: {deleted: true, view}""")
def delete_view(req):
    project = _project(req)
    return {"deleted": True,
            "view": views.delete_view(req.conn, project, _view_id(req))}


def favourites_payload(conn, project):
    """{project, favourites}: each task favourite with the task's ``title``
    and ``status``, each view favourite with the view's ``name``."""
    out = []
    for f in views.list_favourites(conn, project):
        if f["kind"] == "task":
            t = db.get_task(conn, project, f["ref"])
            if t is None:
                continue
            f["title"], f["status"] = t["title"], t["status"]
        else:
            try:
                f["name"] = views.get_view(conn, project, f["ref"])["name"]
            except (KeyError, ValueError):
                continue
        out.append(f)
    return {"project": project, "favourites": out}


def _kind(body):
    kind = body.get("kind")
    if kind not in views.FAVOURITE_KINDS:
        raise HTTPError(400, "kind must be task or view", field="kind")
    return kind


def _ref(kind, ref):
    if kind == "view":
        try:
            return int(ref)
        except (TypeError, ValueError):
            raise HTTPError(404, "no view %r" % (ref,)) from None
    if not isinstance(ref, str) or not ref:
        raise HTTPError(400, "ref must be the task slug", field="ref")
    return ref


@route("GET", "favourites/<project>", doc="""the project's favourites by
       position: {project, favourites: [{kind, ref, position, created,
       title + status (tasks) or name (views)}]}""")
def list_favourites(req):
    return favourites_payload(req.conn, _project(req))


@route("POST", "favourites/<project>", doc="""{kind: task|view, ref:
       slug|view id, position?}: star it (again: only moves it); 201 +
       {project, favourites}""")
def add_favourite(req):
    project = _project(req)
    _fields(req.body, ("kind", "ref", "position"))
    kind = _kind(req.body)
    views.add_favourite(req.conn, project, kind, _ref(kind, req.body.get("ref")),
                        position=_position(req.body))
    return 201, favourites_payload(req.conn, project), {}


@route("PUT", "favourites/<project>/order", doc="""{items: [{kind, ref},
       ...]}: put the favourites in this order; {project, favourites}""")
def order_favourites(req):
    project = _project(req)
    _fields(req.body, ("items",))
    items = req.body.get("items")
    if not isinstance(items, list) or not all(
            isinstance(i, dict) and set(i) == {"kind", "ref"} for i in items):
        raise HTTPError(400, "items must be a list of {kind, ref}",
                        field="items")
    try:
        views.reorder_favourites(req.conn, project,
                                 [(i["kind"], i["ref"]) for i in items])
    except ValueError as e:
        _bad(e, "items")
    return favourites_payload(req.conn, project)


@route("DELETE", "favourites/<project>/<kind>/<ref>", doc="""un-star a
       task (``ref`` = slug) or view (``ref`` = id): {removed: bool,
       project, favourites}""")
def remove_favourite(req):
    project = _project(req)
    kind = req.params["kind"]
    if kind not in views.FAVOURITE_KINDS:
        raise HTTPError(404, "no favourite kind %r" % kind)
    removed = views.remove_favourite(req.conn, project, kind,
                                     req.params["ref"])
    return dict(favourites_payload(req.conn, project), removed=removed)
