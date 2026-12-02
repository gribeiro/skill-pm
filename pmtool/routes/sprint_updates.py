"""``/api/sprint-updates``: a sprint's written status updates
(``pmtool.sprint_updates``), shown in the board's sprint strip.

An update is ``{id, project, sprint, health, body, author, created}``:
``health`` is ``on-track``, ``at-risk`` or ``off-track``, ``author`` is
``pm``, ``you`` or ``worker``, ``created`` is UTC
(``YYYY-MM-DDTHH:MM:SSZ``). Lists are newest first. The board always posts
as ``you`` and can delete only updates by ``you`` (403 otherwise); a body is
1..16 KiB of text (``storage.MAX_BODY``, 400 otherwise).
"""

from pmtool import db, sprint_text, sprint_updates, text_mask
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project

FIELDS = ("health", "body")


def _sprint(req):
    project = require_project(req.conn, req.params["project"],
                              "sprint updates")
    name = " ".join(req.params["sprint"].split())
    s = db.get_sprint(req.conn, project, name)
    if s is None:
        raise HTTPError(404, "no sprint %s in project %r"
                        % (sprint_text.named(name), project))
    return project, s["name"]


@route("GET", "sprint-updates/<project>", doc="""every sprint update of
       the project, newest first: {project, updates}""")
def project_updates(req):
    project = require_project(req.conn, req.params["project"],
                              "sprint updates")
    return {"project": project,
            "updates": sprint_updates.list_sprint_updates(req.conn,
                                                          project)}


@route("GET", "sprint-updates/<project>/<sprint>", doc="""one sprint's
       updates, newest first: {project, sprint, updates}""")
def sprint_list(req):
    project, name = _sprint(req)
    return {"project": project, "sprint": name,
            "updates": sprint_updates.list_sprint_updates(req.conn, project,
                                                          name)}


@route("POST", "sprint-updates/<project>/<sprint>", doc="""{health, body}:
       post an update as ``you``; 201 + the update""")
def add_update(req):
    project, name = _sprint(req)
    unknown = sorted(set(req.body) - set(FIELDS))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(FIELDS)))
    health = req.body.get("health")
    if health not in sprint_updates.HEALTHS:
        raise HTTPError(400, "Pick on track, at risk or off track.",
                        field="health")
    body = req.body.get("body")
    if not isinstance(body, str) or not body.strip():
        raise HTTPError(400, "Write the update first.", field="body")
    try:
        u = sprint_updates.add_sprint_update(req.conn, project, name, health,
                                             body, author="you",
                                             writer=text_mask.USER)
    except ValueError as e:
        raise HTTPError(400, str(e), field="body") from None
    return 201, u, {}


@route("DELETE", "sprint-updates/<project>/<sprint>/<id>", doc="""delete
       one of your own updates: {deleted: true, update} (403 for the PM's
       or a worker's)""")
def delete_update(req):
    project, name = _sprint(req)
    try:
        uid = int(req.params["id"])
    except ValueError:
        raise HTTPError(404, "no sprint update %r" % req.params["id"]) \
            from None
    u = sprint_updates.get_sprint_update(req.conn, project, uid)
    if u["sprint"] != name:
        raise HTTPError(404, "no update %d on sprint %s"
                        % (uid, sprint_text.named(name)))
    if u["author"] != "you":
        raise HTTPError(403, "only your own updates can be deleted here "
                        "(this one is by the %s)" % u["author"])
    sprint_updates.delete_sprint_update(req.conn, project, uid)
    return {"deleted": True, "update": u}
