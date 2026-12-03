"""``GET /api/plugin-suggestions/<project>``: work the project keeps
repeating that a plugin could take over (:func:`pmtool.plugin_suggest.
suggest`, the payload of ``pm insights plugins --json``), and ``POST
.../answer``: the user's answer (:func:`pmtool.plugin_suggest_answers.
answer`; the board writes as you, from this computer only). Its own
namespace, so nothing shadows the Insights store's routes."""

from pmtool import db, plugin_suggest
from pmtool.routes import HTTPError, route

ANSWER_FIELDS = ("id", "answer", "dry_run")


def _repo(req):
    repo = getattr(req.server, "repo_hint", None)
    from pmtool import gitops
    try:
        return gitops.repo_root(repo) if repo else None
    except Exception:  # noqa: BLE001 - not a repository: none
        return None


def _loopback_only(req):
    # pmtool.lan_rules.LOOPBACK_ONLY: Create files plugin work, so an
    # answer comes from this computer, as plugins are turned on here.
    from pmtool import lan_rules
    lan_rules.loopback_only(req, "plugin suggestions are answered from "
                                 "this computer only")


@route("GET", "plugin-suggestions/<project>", query="all=", doc="""plugin
       suggestions counted from the project's history, no model
       (``plugin_suggest.suggest``, as ``pm insights plugins --json``):
       {project, generated, history: {closed_sprints, done_tasks, enough},
       suggestions: [{id, detector, kind, plugin, sentence, subject,
       evidence: {tasks, kb, triage, requests, sprints, counts:
       {occurrences, sprints, in_window}}, saving: {occurrences, sprints,
       unit, text}, answer}], answered: [...], note}; ``all=1`` also lists
       the declined ones in ``answered``; a bad ``all``: 400, an unknown
       project: 404""")
def get_suggestions(req):
    project = req.params["project"]
    if db.get_project(req.conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    every = req.query.get("all") or "0"
    if every not in ("0", "1"):
        raise HTTPError(400, "all must be 0 or 1", field="all")
    try:
        return plugin_suggest.suggest(req.conn, project, all=every == "1",
                                      repo=_repo(req))
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None


@route("POST", "plugin-suggestions/<project>/answer", guard=_loopback_only,
       doc="""{id, answer: create|later|never|undo, dry_run}: the user's
       answer to a plugin suggestion, as ``pm insights plugins answer``
       (``plugin_suggest_answers.answer``; the board writes as you,
       loopback clients only): {suggestion (its answer folded), made:
       {kind: task, slug, status, existing} or {kind: kb, slug, existing}
       or null}, plus ``draft`` with ``dry_run`` and ``undone`` for undo;
       201 when create made a task or page, 200 otherwise (a second create
       returns the first task); 400 a bad field or an id not suggested
       now, 404 unknown project, 409 already answered or nothing to
       undo""")
def post_answer(req):
    from pmtool import plugin_suggest_answers as psa, text_mask
    project = req.params["project"]
    if db.get_project(req.conn, project) is None:
        raise HTTPError(404, "unknown project %r" % project)
    body = req.body
    unknown = sorted(k for k in body if k not in ANSWER_FIELDS)
    if unknown:
        shown = [k for k in unknown if k.isidentifier() and len(k) <= 32]
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)" % (
            ", ".join(shown) or "?", ", ".join(ANSWER_FIELDS)))
    sid, action = body.get("id"), body.get("answer")
    if not isinstance(sid, str) or not sid.strip() or len(sid) > 200:
        raise HTTPError(400, "id must be a suggestion's id", field="id")
    if action not in psa.ACTIONS:
        raise HTTPError(400, "answer must be one of %s" % ", ".join(
            psa.ACTIONS), field="answer")
    dry = body.get("dry_run", False)
    if not isinstance(dry, bool):
        raise HTTPError(400, "dry_run must be true or false",
                        field="dry_run")
    try:
        out = psa.answer(req.conn, project, sid, action, psa.YOU,
                         dry_run=dry, repo=_repo(req),
                         writer=text_mask.USER, host="board")
    except psa.Refused as e:
        raise HTTPError(403, str(e)) from None
    except db.Conflict as e:
        raise HTTPError(409, str(e)) from None
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
    except ValueError as e:
        raise HTTPError(400, str(e)) from None
    status = out.pop("status")
    return (status, out, None) if status != 200 else out
