"""Run routes for the Skill board (docs/skill-board.md, section 9).

Starting, stopping and answering a saved job run start or end a program
with the user's full file and network access, so they stay on this
computer (``lan_rules.LOOPBACK_ONLY``): a device on the network can read
runs and history with its board session but never start one. Reads settle
runs that ended (never start one) and are sent ``no-store``.
"""

from pmtool import lan_rules, skill_results, skill_runtime, skills, text_mask
from pmtool.routes import HTTPError, route
from pmtool.routes.skills import NETWORK_REFUSAL


def _local(req):
    lan_rules.loopback_only(req, NETWORK_REFUSAL)


def _run_id(req):
    try:
        return skills.decimal("id", req.params["id"])
    except skills.Invalid:
        raise HTTPError(404, "Unknown saved job run.") from None


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except skills.Invalid as e:
        raise HTTPError(400, str(e), field=e.field) from None
    except skill_runtime.Stale as e:
        return {"__stale__": str(e)}
    except skills.Conflict as e:
        raise HTTPError(409, str(e)) from None
    except KeyError as e:
        raise HTTPError(404, e.args[0] if e.args else "Not found.") from None


def _project(req):
    project = req.params["project"]
    if skill_results.db_project(req.conn, project) is None:
        raise HTTPError(404, "Unknown project.")
    return project


@route("POST", "skills/<project>/jobs/<slug>/run", guard=_local,
       doc="Start a run of a saved job with {revision} (202, {run}).")
def run(req):
    body = req.body
    if set(body) - {"revision"}:
        raise HTTPError(400, "Unknown saved job field.", field="revision")
    revision = body.get("revision")
    if type(revision) is not int or revision < 0:
        raise HTTPError(400, "Use a non-negative integer.", field="revision")
    out = _call(skill_runtime.start, req.conn, _project(req),
                req.params["slug"], revision, hint=req.server.repo_hint)
    return 202, {"run": out}, {}


def _query_int(req, name):
    raw = req.query.get(name)
    if raw is None:
        return None
    try:
        return skills.decimal(name, raw)
    except skills.Invalid as e:
        raise HTTPError(400, str(e), field=e.field) from None


@route("GET", "skills/<project>/runs", query="slug=&before=&limit=",
       doc="Saved job run history, newest first: {project,runs,next_before}.")
def history(req):
    project = _project(req)
    limit = _query_int(req, "limit")
    skill_runtime.reconcile(req.conn, project)
    return _call(skill_results.history, req.conn, project,
                 req.query.get("slug") or None, _query_int(req, "before"),
                 skill_results.HISTORY_LIMIT if limit is None else limit)


@route("GET", "skills/<project>/runs/<id>", doc="One saved job run ({run}).")
def show(req):
    project, run_id = _project(req), _run_id(req)
    _call(skill_results.get_row, req.conn, project, run_id)
    skill_runtime.settle(req.conn, project, run_id)
    row = _call(skill_results.get_row, req.conn, project, run_id)
    return {"run": skill_results.public(req.conn, row)}


@route("POST", "skills/<project>/runs/<id>/stop", guard=_local,
       doc="Stop a saved job run with {} ({run}, possibly stopping).")
def stop(req):
    if req.body:
        raise HTTPError(400, "Send an empty object.", field="body")
    return {"run": _call(skill_runtime.stop, req.conn, _project(req),
                         _run_id(req))}


@route("POST", "skills/<project>/runs/<id>/answer", guard=_local,
       doc="Answer a saved job run's question with {ask_id,text} "
           "(202, {run}); 409 {error, stale} when it changed.")
def answer(req):
    out = _call(skill_runtime.answer, req.conn, _project(req), _run_id(req),
                req.body, text_mask.USER, hint=req.server.repo_hint)
    if "__stale__" in out:
        return 409, {"error": out["__stale__"], "stale": True}, {}
    return 202, {"run": out}, {}
