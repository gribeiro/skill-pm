"""Local-only Undo for the atomic batch from a source-bearing saved job."""

from pmtool import skill_source_outputs
from pmtool.routes import HTTPError, route
from pmtool.routes.skill_runs import _call, _local, _project, _run_id


@route("POST", "skills/<project>/runs/<id>/undo", guard=_local,
       doc="Undo a source run's additions with {} ({knowledge,triage}).")
def undo(req):
    if req.body:
        raise HTTPError(400, "Send an empty object.", field="body")
    return _call(skill_source_outputs.undo, req.conn, _project(req), _run_id(req))
