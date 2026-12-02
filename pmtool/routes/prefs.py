"""``/api/prefs``: board preferences (``pmtool.prefs``)."""

from pmtool import launch_claim, prefs
from pmtool.routes import HTTPError, route


@route("GET", "prefs", query="project=", doc="""``prefs.prefs_view``:
       {project, global, overrides, prefs} (``prefs`` = global merged with
       the project's), without pm's internal keys (``launch.*``); unknown
       project -> 404""")
def get_prefs(req):
    return prefs.prefs_view(req.conn, req.query.get("project") or None,
                            include_internal=False)


@route("PUT", "prefs", doc="""{scope, project?, key, value}:
       ``prefs.set_pref``; ``value`` null deletes; 200 + the GET payload for
       that project. Bad scope/key/value -> 400, unknown project -> 404,
       a reserved ``plugins.`` or ``squads.`` key (squad type
       acceptances and grants), ``qa.budget`` (the QA cap: its own route),
       a plugin's trust-gated setting (``prefs.check_writable``) or an
       internal ``launch.`` key -> 403""")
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
    try:
        prefs.check_writable(body["key"])
    except PermissionError as e:
        raise HTTPError(403, str(e), field="key")
    project = body.get("project")
    if prefs.internal(body["key"]):
        if body["key"].startswith(launch_claim.PREFIX):
            # Never `pm prefs unset`: while its holder runs, that would let
            # a second launch start beside it.
            raise HTTPError(403, launch_claim.pref_refusal(
                req.conn, project if isinstance(project, str) else None,
                body["key"]), field="key")
        raise HTTPError(403, "%s is pm's own bookkeeping, not a board "
                        "preference: the board never changes it"
                        % body["key"], field="key")
    if project is not None and not isinstance(project, str):
        raise HTTPError(400, "field 'project' must be a string",
                        field="project")
    prefs.set_pref(req.conn, body["scope"], body["key"], body["value"],
                   project=project or None)
    return prefs.prefs_view(req.conn, project or None,
                            include_internal=False)
