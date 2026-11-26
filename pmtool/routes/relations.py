"""Sub-task and relation routes for the board's detail sheet
(:mod:`pmtool.relations`). Writes get the server's standard guards (the
Origin check and a JSON object body); events carry ``source:
"local-board"``."""

from pmtool import cli, gitlinks, relations
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_task


def _text(body, key, required=True):
    v = body.get(key, "")
    if not isinstance(v, str):
        raise HTTPError(400, "field %r must be a string" % key, field=key)
    v = v.strip()
    if required and not v:
        raise HTTPError(400, "field %r is required" % key, field=key)
    return v


def _fail(e, field):
    raise HTTPError(400, cli._err_text(e), field=field) from None


@route("POST", "relations/<project>/<slug>/parent", doc="""{parent}: make
       the task a sub-task of ``parent`` ("" = top level); one level deep,
       same project; bad parent -> 400 with ``field``. Returns the task""")
def set_parent(req):
    project, slug = req.params["project"], req.params["slug"]
    require_task(req.conn, project, slug)
    parent = _text(req.body, "parent", required=False)
    try:
        return relations.set_parent(req.conn, project, slug, parent or None,
                                    source="local-board")
    except (KeyError, ValueError) as e:
        _fail(e, "parent")


@route("POST", "relations/<project>/<slug>", doc="""{kind, other, force?}:
       ``kind`` ``duplicate`` (the task is a duplicate of ``other`` and
       moves to done) or ``related``. A duplicate whose branch has unmerged
       commits or whose run is unfinished -> 409 with ``blockers`` unless
       ``force`` is true. Returns the task""")
def relate(req):
    project, slug, body = req.params["project"], req.params["slug"], req.body
    conn = req.conn
    t = require_task(conn, project, slug)
    kind = _text(body, "kind")
    other = _text(body, "other")
    force = body.get("force", False)
    if not isinstance(force, bool):
        raise HTTPError(400, "field 'force' must be true or false",
                        field="force")
    if kind not in relations.KINDS:
        raise HTTPError(400, "kind must be one of %s"
                        % ", ".join(relations.KINDS), field="kind")
    if kind == "duplicate" and not force and not t["duplicate_of"]:
        repo = gitlinks.repo_for(conn, project, req.server.repo_hint)
        why = relations.duplicate_blockers(conn, project, t, repo)
        if why:
            return 409, {"error": "Not marked as a duplicate: %s. Nothing "
                         "is deleted if you mark it anyway."
                         % "; ".join(why), "blockers": why}, {}
    try:
        return relations.relate(conn, project, slug, kind, other,
                                force=True, source="local-board")
    except (KeyError, ValueError) as e:
        _fail(e, "other")


@route("DELETE", "relations/<project>/<slug>/<other>", query="kind=",
       doc="""remove the links between the two tasks (only ``kind`` when
       given); none -> 404. A duplicate keeps its status. Returns
       ``{task, removed}``""")
def unrelate(req):
    project, slug = req.params["project"], req.params["slug"]
    require_task(req.conn, project, slug)
    kind = req.query.get("kind") or None
    try:
        return relations.unrelate(req.conn, project, slug,
                                  req.params["other"], kind=kind,
                                  source="local-board")
    except ValueError as e:
        _fail(e, "kind")
