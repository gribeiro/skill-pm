"""Schedule routes for the Skill board."""

from pmtool import skill_schedules as schedules, skills
from pmtool.routes import HTTPError, route
from pmtool.routes.skill_runs import _query_int
from pmtool.routes.skills import _call, _local

JOB = "skills/<project>/jobs/<slug>/schedule"
SCHEDULER = "skill-scheduler"


def _job(req, operation, *args, **kwargs):
    return _call(req, operation, req.params["slug"], *args, **kwargs)


@route("GET", JOB, doc="Read a job's schedule ({schedule}, nullable).")
def show(req):
    return _job(req, schedules.show)


@route("PUT", JOB, guard=_local,
       doc="Save a schedule rule with {revision,job_revision,rule}. Returns {schedule}.")
def set_rule(req):
    return _job(req, schedules.set_rule, req.body)


@route("POST", JOB + "/pause", guard=_local,
       doc="Pause a schedule with {revision}. Returns {schedule}.")
def pause(req):
    return _job(req, schedules.pause, req.body)


@route("POST", JOB + "/resume", guard=_local,
       doc="Resume a schedule with {revision,job_revision}. Returns {schedule}.")
def resume(req):
    return _job(req, schedules.resume, req.body)


@route("POST", JOB + "/skip-next", guard=_local,
       doc="Arm a schedule's next skip with {revision}. Returns {schedule}.")
def skip_next(req):
    return _job(req, schedules.skip_next, req.body)


@route("POST", JOB + "/run-now", guard=_local,
       doc="Request a scheduled run with {revision,job_revision} (202, {run} when available).")
def run_now(req):
    return 202, _job(req, schedules.run_now, req.body, hint=req.server.repo_hint), {}


@route("DELETE", JOB, query="revision=N", guard=_local,
       doc="Remove a schedule and keep its history. Returns {schedule:null}.")
def remove(req):
    return _job(req, schedules.remove, _query_int(req, "revision"))


@route("GET", JOB + "/history", query="before=&limit=",
       doc="Read schedule attempts newest first ({attempts,next_before}).")
def history(req):
    limit = _query_int(req, "limit")
    return _job(req, schedules.history, _query_int(req, "before"),
                20 if limit is None else limit)


@route("GET", SCHEDULER, doc="Read global scheduler status ({scheduler}).")
def status(req):
    return schedules.scheduler_status(req.conn)


def _global_change(req, operation):
    try:
        return operation(req.conn, req.body)
    except skills.Invalid as error:
        raise HTTPError(400, str(error), field=error.field) from None
    except skills.Conflict as error:
        raise HTTPError(409, str(error)) from None


@route("POST", SCHEDULER + "/pause", guard=_local,
       doc="Pause all schedules with {revision}. Returns {scheduler}.")
def pause_all(req):
    return _global_change(req, schedules.pause_all)


@route("POST", SCHEDULER + "/resume", guard=_local,
       doc="Resume all schedules with {revision}. Returns {scheduler}.")
def resume_all(req):
    return _global_change(req, schedules.resume_all)
