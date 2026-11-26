"""``/api/prefs``: board preferences (``pmtool.prefs``)."""

from pmtool import prefs
from pmtool.routes import HTTPError, route


@route("GET", "prefs", query="project=", doc="""``prefs.prefs_view``:
       {project, global, overrides, prefs} (``prefs`` = global merged with
       the project's); unknown project -> 404""")
def get_prefs(req):
    return prefs.prefs_view(req.conn, req.query.get("project") or None)


@route("PUT", "prefs", doc="""{scope, project?, key, value}:
       ``prefs.set_pref``; ``value`` null deletes; 200 + the GET payload for
       that project. Bad scope/key/value -> 400, unknown project -> 404,
       a reserved ``plugins.`` key -> 403""")
def put_prefs(req):
    """Set (or, with ``value: null``, delete) one pref; returns the
    ``GET /api/prefs`` payload of its project."""
    body = req.body
    allowed = ("scope", "project", "key", "value")
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(allowed)))
    for k in ("scope", "key", "value"):
        if k not in body:
            raise HTTPError(400, "field %r is required" % k, field=k)
    if prefs.reserved(body["key"]):
        raise HTTPError(403, "%s is reserved: plugins are enabled and "
                        "disabled with `pm plugin`" % body["key"],
                        field="key")
    project = body.get("project")
    if project is not None and not isinstance(project, str):
        raise HTTPError(400, "field 'project' must be a string",
                        field="project")
    prefs.set_pref(req.conn, body["scope"], body["key"], body["value"],
                   project=project or None)
    return prefs.prefs_view(req.conn, project or None)
