"""One squad type's text for the board's squad page (squads-page-type;
docs/squad-types.md, docs/design/squads.md section 19).

The squads read carries each squad's type in brief (``type``: name,
origin, digest, acceptance, grants) and never its text, which can be up
to 32 KB per type. The squad page fetches one type's text here when you
open its disclosure: its ``## Lead``, ``## Worker`` and ``## Done when``
sections, masked as the loader masks them (:mod:`pmtool.squad_types`).

The types are the ones the squads read sees (pm's built-ins and the
user's pm home; the board has no checkout of the project, so a
repository's own type file is not looked at), resolved as a squad uses
them (:func:`pmtool.squad_type_use.resolve`): ``build`` is always pm's
own. Read only: no statement, no write; accepting a type and granting a
tool stay at a terminal (``pm squad type accept``, ``pm squad grant``)."""

from pmtool import squad_type_use
from pmtool import squad_types as st
from pmtool.routes import HTTPError, route

_KEYS = ("name", "origin", "built_in", "path", "digest", "description",
         "delivers", "review", "check", "needs", "scope", "template",
         "lead", "worker", "done_when", "done_items", "masked", "bytes")


@route("GET", "squad-types/<name>", doc="""one squad type's text, for the
       squad page's disclosure: ``{type: {name, origin, built_in, path,
       digest, description, delivers, review, check, needs, scope,
       template, lead, worker, done_when, done_items, masked, bytes}}``,
       masked; built-ins and your pm home's only (a built-in's ``path`` is
       null); 404 for a type the board can't use or find""")
def squad_type_text(req):
    name = req.params["name"]
    if not st.NAME_RE.match(name):
        raise HTTPError(400, "%r is not a squad type's name" % name[:60])
    res = squad_type_use.resolve(name, squad_type_use.load(None))
    t = res["type"]
    if t is None:
        raise HTTPError(404, res["problem"] or "no squad type %r" % name)
    out = {k: t.get(k) for k in _KEYS}
    if t.get("overrides"):
        out["overrides"] = t["overrides"]
    if t["built_in"]:
        out["path"] = None   # where pm is installed: not the board's to show
    return {"type": out}
