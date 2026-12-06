"""Archiving a squad from the board (:mod:`pmtool.squad_archive`;
README_AGENTS.md, "Archiving a squad"). The board acts as you (the user).

``GET .../archive`` says what an archive would meet (the guard, as data)
without doing it; ``POST .../archive`` archives, refusing with 409 and the
open items unless ``{"confirm": true}``; ``POST .../restore`` restores,
refusing with 409 and the conflicts when another squad took its paths.
Every refusal is ``{error, reason, open?, conflicts?}`` (``reason``:
``open``, ``qa``, ``archived``, ``not_archived``, ``scope``, ``rights``);
an unknown project or squad is a 404."""

from pmtool import db, lan_rules, squad_archive as sa, squad_messages as sm, \
    squads
from pmtool.routes import HTTPError, route
from pmtool.routes.squads import board_rows


def _squad(req):
    p, name = req.params["project"], req.params["name"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    sq = squads.get_squad(req.conn, p, name)
    if sq is None:
        raise HTTPError(404, "no squad %r in project %r" % (name, p))
    return p, sq["name"]


def _repo(req, project):
    from pmtool import gitlinks
    try:
        return gitlinks.repo_for(req.conn, project,
                                 getattr(req.server, "repo_hint", None))
    except Exception:  # noqa: BLE001 - the guard says it couldn't check
        return None


def _row(req, project, name):
    return [r for r in board_rows(req, project, archived=True)
            if r["name"] == name][0]


def _refused(e):
    body = {"error": str(e), "reason": e.reason}
    body.update(e.data)
    return (403 if e.reason == "rights" else 409), body, None


@route("GET", "squads/<project>/<name>/archive", doc="""what archiving the
       squad would meet now, without doing it: ``{squad, archived,
       archived_at, refused: {reason, message} or null (what no confirm
       overrides: already archived, the QA squad while QA is on), open:
       [{kind, text, ...}] (what a confirm does: lead_running,
       lead_unknown, tasks, unmerged, branch_unchecked, unread,
       question)}``""")
def get_archive(req):
    p, name = _squad(req)
    return sa.preview(req.conn, p, name, sm.YOU, _repo(req, p))


@route("POST", "squads/<project>/<name>/archive", doc="""{confirm?}:
       archive the squad (hidden from the lists, history kept); with open
       work, 409 ``{error, reason: "open", open}`` unless ``confirm`` is
       true, which stops a running lead first; 200 ``{squad (the row),
       archived_at, open (recorded on the event), stopped}``""")
@lan_rules.agent_action("squad_archive", started=lambda req, body: bool(
    (body or {}).get("stopped")))
def post_archive(req):
    p, name = _squad(req)
    body = req.body or {}
    unknown = sorted(set(body) - {"confirm"})
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: confirm)"
                        % ", ".join(unknown))
    confirm = body.get("confirm", False)
    if not isinstance(confirm, bool):
        raise HTTPError(400, "'confirm' must be true or false",
                        field="confirm")
    try:
        out = sa.archive(req.conn, p, name, yes=confirm,
                         caller=sm.board_caller(), repo=_repo(req, p))
    except sa.Refused as e:
        return _refused(e)
    except db.Conflict as e:
        return 409, {"error": str(e), "reason": "busy"}, None
    return {"squad": _row(req, p, name), "archived_at": out["archived_at"],
            "open": out["open"], "stopped": out["stopped"]}


@route("POST", "squads/<project>/<name>/restore", doc="""{}: restore an
       archived squad (listed again, owns its scope again; nothing is
       launched); 409 ``{error, reason: "scope", conflicts: [{squad, glob,
       theirs, path?}]}`` when another squad took its paths; 200
       ``{squad (the row), overlaps}`` (``overlaps``: globs shared with
       another squad, where the longest match decides)""")
def post_restore(req):
    p, name = _squad(req)
    if req.body:
        raise HTTPError(400, "unknown field(s): %s"
                        % ", ".join(sorted(req.body)))
    try:
        out = sa.restore(req.conn, p, name, caller=sm.board_caller())
    except sa.Refused as e:
        return _refused(e)
    return {"squad": _row(req, p, name), "overlaps": out["overlaps"]}
