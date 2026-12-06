"""A squad's lead model from the board (task squad-lead-on-codex;
:mod:`pmtool.squad_lead_codex`, docs/hosts.md "Squad leads on Codex").

``POST /api/squads/<project>/<name>/lead-model`` ``{model}`` stores the
model the squad's next launch runs its lead on, as ``pm squad update
NAME --lead-model M`` does: an enabled model of the registry (one on the
codex runner runs the lead as a headless ``codex exec`` session), or
``null``/``""`` to clear it (the lead then runs on the squad's worker
model). A running lead keeps its model. It starts nothing, so it is a
plain settings write, like the project's worker model. Answers ``{squad
(the row), lead_model}``; 400 with ``field`` for a bad model, 404 for an
unknown project or squad."""

from pmtool import db, model_api, squad_actions, squad_lead_codex, squads
from pmtool.routes import HTTPError, route


@route("POST", "squads/<project>/<name>/lead-model",
       doc="""{model: NAME|null}: the model the squad's next launch runs
       its lead on (``pm squad update NAME --lead-model``; a model on the
       codex runner runs it as a headless ``codex exec`` session; null
       clears it: the worker model); ``{squad (the row), lead_model}``""")
def post_lead_model(req):
    p, name = req.params["project"], req.params["name"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    sq = squads.get_squad(req.conn, p, name)
    if sq is None:
        raise HTTPError(404, "no squad %r in project %r" % (name, p))
    body = req.body or {}
    model_api._check_fields(body, ("model",))
    m = body.get("model")
    if m is not None and not isinstance(m, str):
        raise HTTPError(400, "'model' must be a model's name or null",
                        field="model")
    try:
        value = squad_lead_codex.set_lead_model(req.conn, p, sq["name"], m)
    except ValueError as e:
        raise HTTPError(400, str(e), field="model") from None
    rows = [r for r in squads.board_rows(req.conn, p, archived=True)
            if r["name"] == sq["name"]]
    row = squad_actions.decorate(req.conn, p, rows, client=req)[0] \
        if rows else None
    return {"squad": row, "lead_model": value}
