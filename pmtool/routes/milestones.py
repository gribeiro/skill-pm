"""``/api/milestones``: a project's milestones with their progress
(:mod:`pmtool.milestones`), for the board's sprint strip, Sprint picker and
Settings > Milestones.

A milestone in a response is its row (``id, project, name, goal, target,
status, position, created, updated, closed``) plus its progress:
``sprints`` ([{name, status, done, total}] by position), ``sprint_counts``
({closed, total}), ``tasks`` ({done, total, duplicates}: as ``pm stats``
counts them), ``ratio``, ``days_left`` and ``overdue``. Lists are open
milestones first, each group by position.

Writes get the server's standard guards (the Origin check and a JSON
object body); what the board sends is the user's own text
(``writer=USER``). Errors carry ``field`` where one is at fault: 400 bad
value, 404 unknown project or milestone, 409 closing one with open
sprints without ``force``.
"""

from pmtool import milestones as ms, text_mask
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project

FIELDS = ("name", "goal", "target")


def _project(req):
    return require_project(req.conn, req.params["project"], "milestones")


def _milestone(req):
    project = _project(req)
    try:
        mid = int(req.params["id"])
    except ValueError:
        mid = None
    m = ms.get_by_id(req.conn, project, mid) if mid is not None else None
    if m is None:
        raise HTTPError(404, "no milestone %r in project %r"
                        % (req.params["id"], project))
    return project, m


def _fields(body, allowed):
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(k for k in unknown if len(k) <= 32),
                           ", ".join(allowed)))
    for k in ("name", "goal", "target"):
        if k in body and body[k] is not None and \
                not isinstance(body[k], str):
            raise HTTPError(400, "%s must be a string" % k, field=k)


def _field_of(message):
    """The field a pmtool.milestones ValueError is about."""
    if message.startswith("target "):
        return "target"
    if message.startswith("milestone goal "):
        return "goal"
    return "name"


@route("GET", "milestones/<project>", doc="""the project's milestones with
       their progress: {project, milestones}""")
def list_milestones(req):
    project = _project(req)
    return {"project": project,
            "milestones": ms.progress(req.conn, project)}


@route("POST", "milestones/<project>", doc="""{name, goal?, target?}: add
       an open milestone (target YYYY-MM-DD or empty); 201 + the milestone
       with its progress""")
def add_milestone(req):
    project = _project(req)
    _fields(req.body, FIELDS)
    if not (req.body.get("name") or "").strip():
        raise HTTPError(400, "Name the milestone first.", field="name")
    try:
        m = ms.add_milestone(req.conn, project, req.body["name"],
                             goal=req.body.get("goal") or "",
                             target=req.body.get("target"),
                             writer=text_mask.USER)
    except ValueError as e:
        raise HTTPError(400, str(e), field=_field_of(str(e))) from None
    return 201, ms.progress(req.conn, project, m["name"]), {}


@route("POST", "milestones/<project>/<id>", doc="""{name?, goal?,
       target?}: rename a milestone or change its goal or target (empty
       clears it); the milestone with its progress, plus ``changed``""")
def update_milestone(req):
    project, m = _milestone(req)
    _fields(req.body, FIELDS)
    if not req.body:
        raise HTTPError(400, "nothing to change: send one or more of %s"
                        % ", ".join(FIELDS))
    kw = {}
    if "name" in req.body:
        kw["new_name"] = req.body["name"]
    if "goal" in req.body:
        kw["goal"] = req.body["goal"] or ""
    if "target" in req.body:
        kw["target"] = req.body["target"]
    try:
        out = ms.update_milestone(req.conn, project, m["name"],
                                  writer=text_mask.USER, **kw)
    except ValueError as e:
        raise HTTPError(400, str(e), field=_field_of(str(e))) from None
    p = ms.progress(req.conn, project, out["name"])
    p["changed"] = out["changed"]
    return p


@route("POST", "milestones/<project>/<id>/close", doc="""{force?}: close a
       milestone; 409 while one of its sprints is open, unless ``force``
       is true; the milestone with its progress""")
def close_milestone(req):
    project, m = _milestone(req)
    _fields(req.body, ("force",))
    force = req.body.get("force", False)
    if not isinstance(force, bool):
        raise HTTPError(400, "force must be true or false", field="force")
    if m["status"] == "closed":
        raise HTTPError(400, "milestone %r is already closed" % m["name"])
    left = ms.open_sprints(req.conn, project, m["id"])
    if left and not force:
        raise HTTPError(409, "%s still has %d open sprint%s: %s."
                        % (m["name"], len(left), "" if len(left) == 1
                           else "s", ", ".join(left)))
    ms.close_milestone(req.conn, project, m["name"], force=force)
    return ms.progress(req.conn, project, m["name"])


@route("POST", "milestones/<project>/<id>/reopen", doc="""{}: reopen a
       closed milestone; the milestone with its progress""")
def reopen_milestone(req):
    project, m = _milestone(req)
    _fields(req.body, ())
    ms.reopen_milestone(req.conn, project, m["name"])
    return ms.progress(req.conn, project, m["name"])


@route("POST", "milestones/<project>/<id>/move", doc="""{before: id} |
       {after: id} | {top: true} | {bottom: true}: change a milestone's
       place in the list (open ones stay first), as ``pm milestone move``;
       {project, moved, milestones} (every milestone with its progress)""")
def move_milestone(req):
    project, m = _milestone(req)
    _fields(req.body, ("before", "after", "top", "bottom"))
    kw = {}
    for k in ("before", "after"):
        if req.body.get(k) is not None:
            v = req.body[k]
            other = ms.get_by_id(req.conn, project, v) \
                if isinstance(v, int) and not isinstance(v, bool) else None
            if other is None:
                raise HTTPError(404 if isinstance(v, int) else 400,
                                "%s must be the id of another milestone of "
                                "%s" % (k, project), field=k)
            kw[k] = other["name"]
    for k in ("top", "bottom"):
        if k in req.body:
            if not isinstance(req.body[k], bool):
                raise HTTPError(400, "%s must be true or false" % k, field=k)
            kw[k] = req.body[k]
    try:
        out = ms.move_milestone(req.conn, project, m["name"], **kw)
    except ValueError as e:
        raise HTTPError(400, str(e)) from None
    return {"project": project, "moved": out["moved"],
            "milestones": ms.progress(req.conn, project)}


@route("POST", "sprint-milestone/<project>", doc="""{sprint, milestone}:
       put a sprint in a milestone (its name), or in none ("" or null), as
       ``pm sprint set NAME --milestone M``; {sprint, milestone,
       milestones} (every milestone with its progress)""")
def set_sprint_milestone(req):
    project = _project(req)
    body = req.body
    unknown = sorted(set(body) - {"sprint", "milestone"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: sprint, "
                        "milestone)" % ", ".join(k for k in unknown
                                                 if len(k) <= 32))
    sprint, name = body.get("sprint"), body.get("milestone")
    if not isinstance(sprint, str) or not sprint.strip():
        raise HTTPError(400, "sprint must be a sprint's name", field="sprint")
    if name is not None and not isinstance(name, str):
        raise HTTPError(400, "milestone must be a name, \"\" or null",
                        field="milestone")
    try:
        s = ms.set_sprint_milestone(req.conn, project, sprint, name)
    except KeyError as e:
        msg = str(e.args[0]) if e.args else "not found"
        raise HTTPError(404, msg, field="sprint" if msg.startswith("no sprint")
                        else "milestone") from None
    except ValueError as e:
        raise HTTPError(400, str(e), field="milestone") from None
    m = ms.get_by_id(req.conn, project, s.get("milestone_id")) \
        if s.get("milestone_id") is not None else None
    return {"sprint": s["name"], "milestone": m["name"] if m else None,
            "milestones": ms.progress(req.conn, project)}
