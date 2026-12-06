"""Definition routes for the Skill board."""

from pmtool import lan_rules, skills, text_mask
from pmtool.routes import HTTPError, route

NETWORK_REFUSAL = "Use the board on this computer to change or run saved jobs."


def _local(req):
    lan_rules.loopback_only(req, NETWORK_REFUSAL)


def _call(req, operation, *args, **kwargs):
    try:
        return operation(req.conn, req.params["project"], *args, **kwargs)
    except skills.Invalid as e:
        raise HTTPError(400, str(e), field=e.field) from None
    except skills.Conflict as e:
        raise HTTPError(409, str(e)) from None
    except KeyError as e:
        raise HTTPError(404, e.args[0]) from None


def _hide_sources(job):
    source_ids = job.pop("source_ids", [])
    job.pop("sources", None)
    if source_ids:
        job.pop("latest_run", None)
        job.pop("run_disabled_reason", None)


@route("GET", "skills/<project>", query="deleted=1",
       doc="List Skill board saved jobs and eligible models.")
def list_jobs(req):
    deleted = req.query.get("deleted")
    if deleted not in (None, "1"):
        raise HTTPError(400, "Use deleted=1 to include deleted jobs.", field="deleted")
    out = _call(req, skills.list_jobs, deleted == "1")
    if not lan_rules.this_computer(req):
        for job in out["jobs"]:
            _hide_sources(job)
    return out


@route("POST", "skills/<project>", guard=_local,
       doc="Add a saved job from a JSON definition (201, {job}).")
def add(req):
    return 201, _call(req, skills.add, req.body, writer=text_mask.USER), {}


@route("GET", "skills/<project>/jobs/<slug>", doc="Read one saved job ({job}).")
def show(req):
    out = _call(req, skills.show, req.params["slug"])
    if not lan_rules.this_computer(req):
        _hide_sources(out["job"])
    return out


@route("PATCH", "skills/<project>/jobs/<slug>", guard=_local,
       doc="Edit a saved job with {revision,changes}. Returns {job}.")
def edit(req):
    return _call(req, skills.edit, req.params["slug"], req.body, writer=text_mask.USER)


@route("POST", "skills/<project>/jobs/<slug>/copy", guard=_local,
       doc="Copy a saved job with {slug,title?,builtin_version?} (201, {job}).")
def copy(req):
    return 201, _call(req, skills.copy, req.params["slug"], req.body,
                      writer=text_mask.USER), {}


@route("DELETE", "skills/<project>/jobs/<slug>", query="revision=N", guard=_local,
       doc="Soft-delete a saved job. Returns {job}.")
def delete(req):
    try:
        revision = skills.decimal("revision", req.query.get("revision"))
    except skills.Invalid as e:
        raise HTTPError(400, str(e), field=e.field) from None
    return _call(req, skills.delete, req.params["slug"], revision)
