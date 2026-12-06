"""One squad type's text for the board's squad page (squads-page-type;
docs/squad-types.md, docs/design/squads.md section 19).

The squads read carries each squad's type in brief (``type``: name,
origin, digest, acceptance, grants) and never its text, which can be up
to 32 KB per type. The squad page fetches one type's text here when you
open its disclosure: its ``## Lead``, ``## Worker`` and ``## Done when``
sections, masked as the loader masks them (:mod:`pmtool.squad_types`).

The types are the ones the squads read sees for the project, resolved
as a squad uses them (:func:`pmtool.squad_type_use.resolve`). Read only:
accepting a type and granting a tool stay at a terminal."""

from pmtool import squad_type_use
from pmtool import squad_types as st
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project
from pmtool.routes.squads import project_repo

_KEYS = ("name", "origin", "built_in", "path", "digest", "description",
         "delivers", "review", "check", "needs", "scope", "template",
         "lead", "worker", "done_when", "done_items", "masked", "bytes")


@route("GET", "squad-types/<name>", query="project=",
       doc="""one squad type's text, for the squad page's disclosure: ``{type: {name, origin, built_in, path,
       digest, description, delivers, review, check, needs, scope,
       template, lead, worker, done_when, done_items, masked, bytes}}``,
       masked (a built-in's ``path`` is null); 409 when the project's
       checkout is unknown except for build; 404 for a missing or broken type""")
def squad_type_text(req):
    name = req.params["name"]
    if not st.NAME_RE.match(name):
        raise HTTPError(400, "%r is not a squad type's name" % name[:60])
    project = req.query.get("project")
    repo = None
    if project:
        require_project(req.conn, project, "squad types")
        repo = project_repo(req, project)
    if repo is None and name != squad_type_use.DEFAULT:
        raise HTTPError(409, squad_type_use.unknown_repo(name))
    res = squad_type_use.resolve(name, squad_type_use.load(repo))
    t = res["type"]
    if t is None:
        raise HTTPError(404, res["problem"] or "no squad type %r" % name)
    out = {k: t.get(k) for k in _KEYS}
    if t.get("overrides"):
        out["overrides"] = t["overrides"]
    if t["built_in"]:
        out["path"] = None   # where pm is installed: not the board's to show
    return {"type": out}
