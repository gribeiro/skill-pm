"""``GET /api/plugin-suggestions/<project>``: work the project keeps
repeating that a plugin could take over (:func:`pmtool.plugin_suggest.
suggest`, the payload of ``pm insights plugins --json``). Read-only; its
own namespace, so nothing shadows the Insights store's routes."""

from pmtool import db, plugin_suggest
from pmtool.routes import HTTPError, route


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
    repo = getattr(req.server, "repo_hint", None)
    from pmtool import gitops
    try:
        repo = gitops.repo_root(repo) if repo else None
    except Exception:  # noqa: BLE001 - not a repository: none
        repo = None
    try:
        return plugin_suggest.suggest(req.conn, project, all=every == "1",
                                      repo=repo)
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else str(e)) from None
