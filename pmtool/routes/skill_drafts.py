"""Draft routes for the Skill board: a saved job drafted from your words
(pmtool/skill_draft.py; docs/skill-board.md, "Draft a saved job from
words").

Starting a draft, answering it, trying it again, cancelling, discarding
and saving it start or stop a program on this computer or write a saved
job, so they stay on this computer (``lan_rules.LOOPBACK_ONLY``). A
device on the network may read drafts (the list and one draft); a read
settles a run that ended and never starts one.
"""

from pmtool import db, lan_rules, skills, text_mask
from pmtool import skill_draft as sd
from pmtool import skill_draft_run as sdr
from pmtool.routes import HTTPError, route

NETWORK_REFUSAL = "Use the board on this computer to draft saved jobs."


def _local(req):
    lan_rules.loopback_only(req, NETWORK_REFUSAL)


def _project(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "Unknown project.")
    return p


def _id(req, p):
    try:
        did = sd.check_id(req.params["id"])
        sd.read(p, did)
    except (ValueError, KeyError):
        raise HTTPError(404, sd.UNKNOWN) from None
    return did


def _ctx(req):
    return {"hint": req.server.repo_hint, "db_path": req.server.db_path}


def _keys(body, allowed):
    unknown = set(body) - set(allowed)
    if unknown:
        raise HTTPError(400, "Unknown field.", field=sorted(unknown)[0])


@route("GET", "skills/<project>/drafts", doc="""the project's saved job
       drafts, newest first (at most 50): {project, drafts: [{id, status,
       label, description, title, created, updated, can_answer, can_save,
       can_cancel, can_retry, saved}], limits}""")
def list_drafts(req):
    p = _project(req)
    return {"project": p,
            "drafts": [sd.row(v) for v in sd.list_views(req.conn, p)],
            "limits": sd.limits(req.conn, p)}


@route("POST", "skills/<project>/drafts", guard=_local, doc="""{description}:
       start a draft and its assistant (201, {draft}); 400 an empty or long
       description, the assistant turned off or 3 drafts being written""")
def start(req):
    p = _project(req)
    body = req.body
    _keys(body, ("description",))
    try:
        v = sdr.start(req.conn, p, body.get("description"),
                      writer=text_mask.USER, **_ctx(req))
    except ValueError as e:
        raise HTTPError(400, str(e), field="description") from None
    return 201, {"draft": v}, {}


@route("GET", "skills/<project>/drafts/<id>", doc="""one draft ({draft}):
       status, label, activity, questions, answers, job, understood,
       assumptions, failure, saved, can_*; settled first if its run
       ended""")
def show(req):
    p = _project(req)
    return {"draft": sd.view(req.conn, p, _id(req, p))}


@route("POST", "skills/<project>/drafts/<id>/answers", guard=_local,
       doc="""{round, answers: [{selected: [label], other}]} for the open
       questions; resumes the assistant ({draft}); 409 {error, stale} when
       that round is no longer open""")
def answers(req):
    p = _project(req)
    did = _id(req, p)
    body = req.body
    _keys(body, ("round", "answers"))
    round_ = body.get("round")
    if round_ is not None and (type(round_) is not int or round_ < 1):
        raise HTTPError(400, "Use a round number.", field="round")
    try:
        v = sdr.answer(req.conn, p, did, body.get("answers"), round_=round_,
                       **_ctx(req))
    except sd.Stale as e:
        return 409, {"error": str(e), "stale": True}, {}
    except ValueError as e:
        raise HTTPError(400, str(e), field="answers") from None
    return {"draft": v}


@route("POST", "skills/<project>/drafts/<id>/save", guard=_local,
       doc="""{job?}: save a ready draft as a saved job through the same
       checks as the form (201, {job, draft}); ``job``: your edited
       definition with its slug instead of the draft's; 400 {error, field}
       as the form gets it""")
def save(req):
    p = _project(req)
    did = _id(req, p)
    body = req.body
    _keys(body, ("job",))
    job = body.get("job")
    try:
        out = sd.save(req.conn, p, did, job=job,
                      writer=text_mask.USER if job is not None else None)
    except skills.Invalid as e:
        raise HTTPError(400, str(e), field=e.field) from None
    except ValueError as e:
        raise HTTPError(409, str(e)) from None
    return 201, out, {}


@route("POST", "skills/<project>/drafts/<id>/cancel", guard=_local,
       doc="""stop the assistant of a draft being written or waiting
       ({draft}, status cancelled); 409 when there is nothing to stop""")
def cancel(req):
    p = _project(req)
    did = _id(req, p)
    try:
        return {"draft": sd.cancel(req.conn, p, did)}
    except ValueError as e:
        raise HTTPError(409, str(e)) from None


@route("POST", "skills/<project>/drafts/<id>/retry", guard=_local,
       doc="""start the assistant again on a failed or cancelled draft,
       with its description and answers ({draft}); 409 otherwise""")
def retry(req):
    p = _project(req)
    did = _id(req, p)
    try:
        return {"draft": sdr.retry(req.conn, p, did, **_ctx(req))}
    except ValueError as e:
        raise HTTPError(409, str(e)) from None


@route("DELETE", "skills/<project>/drafts/<id>", guard=_local,
       doc="""discard a draft, stopping its assistant first:
       {project, discarded}""")
def discard(req):
    p = _project(req)
    return sd.discard(req.conn, p, _id(req, p))
