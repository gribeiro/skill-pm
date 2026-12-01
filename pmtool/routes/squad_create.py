"""Creating a squad from the board's Squads page (squad-types-board;
docs/squad-types.md, "On the board"). The board acts as you (the user).

``GET projects/<name>/squad-types`` lists the types the New squad dialog
offers: pm's built-ins and your pm home's (the board has no checkout of
the project, so a repository's own type file isn't looked at, as in the
squads read), each resolved with the project's acceptances, so the
dialog offers the ones pm may use and names the ones waiting for your
acceptance. Read only.

``POST projects/<name>/squads`` creates a squad with
:func:`pmtool.squad_create.create`, the function ``pm squad add`` uses:
the same checks in the same order, the same row, the same ``squad``
event. Creating is all it does: no lead is launched (the squad starts
"Not started"; Start is its own action, ``routes/squad_actions.py``).
A type that isn't built in must already be accepted: accepting stays a
command you run in a terminal (``pm squad type accept NAME``), never a
board action. A refusal is 400 (409 for a name already taken)
``{error, field}`` in plain words, ``field`` one of ``name``, ``goal``,
``scope``, ``type``, for the dialog to show next to that field.

Network devices (docs/lan.md): this route starts no agent, so it carries
no ``lan_rules.agent_action``; like editing tasks, a device that logged
in with the passcode may do it, and the gate refuses one that didn't."""

from pmtool import db, squad_create, squad_type_use, squads, text_mask
from pmtool import squad_types as st
from pmtool.routes import HTTPError, route
from pmtool.routes.core import require_project

FIELDS = ("name", "goal", "scope", "type")
SCOPE_MAX = 50        # globs in one squad's scope
TEXT_MAX = 2000       # characters in a goal
_KEYS = ("name", "origin", "built_in", "digest", "description", "delivers",
         "review", "needs", "scope", "template")


def _types(conn, project):
    """The board's types for ``project``, by name, each with ``usable``,
    ``problem`` and ``acceptance``
    (:func:`pmtool.squad_grants.acceptance`); and the broken ones."""
    from pmtool import squad_grants
    loaded = squad_type_use.load(None)
    accepted = squad_type_use.read(conn, project)["accepted"]
    out = []
    for name in sorted(loaded[0]):
        res = squad_type_use.resolve(name, loaded, accepted)
        t = res["type"] or loaded[0][name]
        row = {k: t.get(k) for k in _KEYS}
        row.update(usable=res["usable"], problem=res["problem"],
                   acceptance=squad_grants.acceptance(t, accepted))
        out.append(row)
    broken = [{"name": n, "origin": b.get("origin"), "problem": b["error"]}
              for n, b in sorted(loaded[1].items())]
    return out, broken


@route("GET", "projects/<name>/squad-types", doc="""the squad
       types the New squad dialog offers: ``{project, default, types: [{name,
       origin, built_in, digest, description, delivers, review, needs,
       scope, template, usable, problem, acceptance}], broken: [{name,
       origin, problem}]}``; pm's built-ins and your pm home's, resolved
       with the project's acceptances (``usable`` false: not accepted,
       changed since, or pm can't use it)""")
def list_types(req):
    project = require_project(req.conn, req.params["name"], "squad types")
    types, broken = _types(req.conn, project)
    return {"project": project, "default": squad_type_use.DEFAULT,
            "types": types, "broken": broken}


def _body(req):
    body = req.body or {}
    unknown = sorted(set(body) - set(FIELDS))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(FIELDS)))
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPError(400, "Give the squad a name.", field="name")
    goal = body.get("goal") or ""
    if not isinstance(goal, str):
        raise HTTPError(400, "The goal must be text.", field="goal")
    if len(goal) > TEXT_MAX:
        raise HTTPError(400, "The goal is too long: at most %d characters."
                        % TEXT_MAX, field="goal")
    scope = body.get("scope") or []
    if not isinstance(scope, list) or not all(
            isinstance(g, str) for g in scope):
        raise HTTPError(400, "The paths must be a list of path patterns.",
                        field="scope")
    scope = [g.strip() for g in scope if g.strip()]
    if len(scope) > SCOPE_MAX:
        raise HTTPError(400, "That is too many paths: at most %d."
                        % SCOPE_MAX, field="scope")
    kind = body.get("type")
    if kind is not None and (not isinstance(kind, str) or not kind):
        raise HTTPError(400, "Pick a type.", field="type")
    return name.strip(), goal.strip(), scope, kind


def _plain(conn, project, name, kind, e):
    """Refusal ``e`` (:class:`pmtool.squad_create.Refused`) in the
    dialog's words: (status, text)."""
    if e.field == "name":
        clean = db.slugify(name)
        if not clean:
            return 400, ("A name needs at least one letter or digit, for "
                         "example docs or grant-writing.")
        sq = squad_create.taken(conn, project, clean)
        if sq is not None:
            text = "There is already a squad called %s in this project" \
                % clean
            if sq.get("archived"):
                text += " (archived: restore it from the archived squads," \
                        " or pick another name)"
            return 409, text + "."
    if e.field == "type" and isinstance(kind, str):
        types, broken = squad_type_use.load(None)
        if not st.NAME_RE.match(kind) or (kind not in types and
                                          kind not in broken):
            return 400, ("There is no squad type called %s. Pick one of "
                         "the types listed." % kind[:60])
    return 400, str(e)   # pm's own sentence (a type to accept, a secret)


@route("POST", "projects/<name>/squads", doc="""{name, goal?, scope?: [glob],
       type?}: create a squad, as ``pm squad add NAME --goal G --scope
       GLOB --type TYPE`` does (the same function): its lead is not
       launched; 201 ``{project, squad (the squads read's row)}``; a
       refusal is 400 (409: the name is taken) ``{error, field}``; a type
       that isn't built in must be accepted first, in a terminal""")
def post_squad(req):
    project = require_project(req.conn, req.params["name"], "squads")
    name, goal, scope, kind = _body(req)
    try:
        sq = squad_create.create(req.conn, project, name, goal=goal,
                                 scope=scope, type_name=kind,
                                 writer=text_mask.USER)
    except squad_create.Refused as e:
        status, text = _plain(req.conn, project, name, kind, e)
        raise HTTPError(status, text, field=e.field) from None
    from pmtool import squad_actions
    rows = [r for r in squads.board_rows(req.conn, project)
            if r["name"] == sq["name"]]
    squad_actions.decorate(req.conn, project, rows, client=req)
    return 201, {"project": project, "squad": rows[0] if rows else sq}, None
