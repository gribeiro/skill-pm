"""``/api/comments``: a task's comment thread (``pmtool.comments``).

The board always posts as ``you``: a client can't pick the author, and it
can edit or delete only comments by ``you`` (403 for the PM's and
workers'). Bodies are 1..16 KiB of text (``storage.MAX_BODY``, 400
otherwise). The thread's GET also returns the task's runs, so the board can
show each review verdict (``pm run finish --verdict``) as the PM's entry
without storing it twice.
"""

from pmtool import comments, db, runs, text_mask
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project, require_task


def _body(req):
    unknown = sorted(set(req.body) - {"body"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: body)"
                        % ", ".join(unknown))
    text = req.body.get("body")
    if not isinstance(text, str) or not text.strip():
        raise HTTPError(400, "Write a comment first.", field="body")
    return text


def _own(req):
    """The comment named by the path, checked against the task and author."""
    project, slug = req.params["project"], req.params["slug"]
    require_task(req.conn, project, slug)
    try:
        cid = int(req.params["id"])
    except ValueError:
        raise HTTPError(404, "no comment %r" % req.params["id"]) from None
    c = comments.get_comment(req.conn, project, cid)
    if c["slug"] != slug:
        raise HTTPError(404, "no comment %d on task %r" % (cid, slug))
    if c["author"] != "you":
        raise HTTPError(403, "only your own comments can be changed here "
                        "(this one is by the %s)" % c["author"])
    return c


@route("GET", "comments/<project>", query="author=&since=", doc="""every
       comment of the project, oldest first, each with ``slug`` and
       ``event_id``; ``author`` keeps one author, ``since`` an event id
       (comments added after it); also ``latest_event_id``""")
def project_comments(req):
    project = require_project(req.conn, req.params["project"], "comments")
    since = req.query.get("since") or None
    if since is not None and not since.isdigit():
        raise HTTPError(400, "since must be an event id")
    return {"project": project,
            "comments": comments.project_comments(
                req.conn, project, author=req.query.get("author") or None,
                since_event=since),
            "latest_event_id": db.latest_event_id(req.conn, project)}


@route("GET", "comments/<project>/<slug>", doc="""the task's thread:
       {project, slug, comments (oldest first), runs (``runs.list_runs``,
       with each review ``verdict``)}""")
def task_comments(req):
    project, slug = req.params["project"], req.params["slug"]
    t = require_task(req.conn, project, slug)
    return {"project": project, "slug": t["slug"],
            "comments": comments.list_comments(req.conn, project, slug),
            "runs": runs.list_runs(req.conn, project, slug)}


@route("POST", "comments/<project>/<slug>", doc="""{body}: comment as
       ``you``; 201 + the comment ({id, task_id, slug, author, body,
       created, edited})""")
def add_comment(req):
    project, slug = req.params["project"], req.params["slug"]
    require_task(req.conn, project, slug)
    c = comments.add_comment(req.conn, project, slug, _body(req),
                             author="you", writer=text_mask.USER)
    return 201, c, {}


@route("PUT", "comments/<project>/<slug>/<id>", doc="""{body}: replace
       the text of your own comment; the comment (403 for the PM's or a
       worker's)""")
def edit_comment(req):
    c = _own(req)
    return comments.edit_comment(req.conn, req.params["project"], c["id"],
                                 _body(req), writer=text_mask.USER)


@route("DELETE", "comments/<project>/<slug>/<id>", doc="""delete your own
       comment: {deleted: true, comment} (403 for the PM's or a
       worker's)""")
def delete_comment(req):
    c = _own(req)
    comments.delete_comment(req.conn, req.params["project"], c["id"])
    return {"deleted": True, "comment": c}
