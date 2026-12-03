"""``/api/needs``: Needs you as questions (:mod:`pmtool.needs_ask`,
docs/needs-you.md). The board reads and answers as you (the user): what you
type is stored as typed. Agents never use this API: the PM and leads ask
with ``pm task ask``."""

from pmtool import db, images, lan_rules, needs_ask as na, skills, text_mask
from pmtool.source_write_flow import SETUP_PREFIX
from pmtool.routes import HTTPError, route


def _ctx(req):
    return {"hint": req.server.repo_hint, "db_path": req.server.db_path}


def _project(req, name):
    if not name or db.get_project(req.conn, name) is None:
        raise HTTPError(404, "unknown project %r" % name, field="project")
    return name


def _all(req, project):
    names = [project] if project else [  # All projects: not the hidden
        p["name"] for p in db.list_projects(req.conn) if not p["hidden"]]
    out = {"project": project or None, "items": [], "answered": [],
           "kept": [], "count": 0}
    local = lan_rules.this_computer(req)
    for p in names:
        one = na.items(req.conn, p, include_sources=local, **_ctx(req))
        for k in ("items", "answered", "kept"):
            out[k] += one[k]
        out["count"] += one["count"]
    if not local:
        for item in out["items"]:
            if item["kind"] == "skill":
                item["read_only"] = True
    return out


def _after_write(req, project):
    """The needs list an answer or undo sends back: with ``rows`` in the
    body (task ids, may be empty) the strip's brief read, as ``GET
    /api/needs?rows=`` gives it (12 KB instead of 125 KB on a 300-task
    board); without it the full read."""
    out = _all(req, project)
    rows = req.body.get("rows")
    if isinstance(rows, list):
        out = na.strip_view(out, [r for r in rows if isinstance(r, str) and r])
    return out


@route("GET", "needs", query="project=&rows=", doc="""Needs you as questions:
       {project, items: [{key (task:SLUG, squad:NAME, request:ID,
       skill:RUN, skill-schedule:JOB_ID, setup:NAME or setup:source:NAME:KEY),
       kind (review, blocked, escalation, yours, ask, squad, request, skill,
       skill_schedule, setup), project, setup: read_only true, no questions,
       command to run in a terminal (source setup is this computer only),
       skill: read_only true on the network, skill_schedule: read_only true
       with job, schedule_revision, body, href and command,
       asker: {who, squad, label}, task, header, question, context,
       questions: [{header, question, multi_select, other, options:
       [{label, description, said, text, confirm?, open?, keep?}]}],
       ask_id, since, images: [image] (the question's, asked with
       --image; [] if none; not on setup)}], answered: [{key, task, choice, text, said,
       reader_label, read, can_undo, held (the line to show while its
       squad's lead, stopped by you, hasn't read it, else null)}], kept:
       [task id], count}; no
       ``project``: every project not hidden from the board. With ``rows`` (task ids, comma
       separated, may be empty): the board strip's read, ``items`` only
       for those tasks and the items not about a task, plus ``waiting``
       {task id: updated} for every waiting task and ``brief: true``""")
@lan_rules.settles("assistant_nudge")
def get_needs(req):
    p = req.query.get("project", "")
    if p:
        _project(req, p)
    out = _all(req, p)
    rows = req.query.get("rows")
    if rows is not None:
        out = na.strip_view(out, [r for r in rows.split(",") if r])
    return out


@route("POST", "needs/<project>/answer", doc="""{key, answers:
       [{selected: [label], other}], confirm?, seen?: {ask_id, updated},
       images? (ids of the item's drafts, at most 6, in order: a task's,
       a squad round's or a request's; never a setup item's),
       rows? (task ids: ``needs`` is then the strip's read, as GET's
       ``rows``)}:
       answer what waits on you; the answer goes to whoever asked (a
       saved job run's key skill:RUN: this computer only, {answers:
       [{selected: [], other}], seen: {ask_id}}, answer {key, kind skill,
       said, reader skill, choice null, images 0, run}). 200
       {answer: {key, kind, said, reader, choice, images (how many went),
       lead?, held? (the line
       to show when its squad's lead was stopped by you: stored, not
       woken)}, needs}; 400 an image that isn't one of the item's drafts,
       or images with “Keep it”; 409 {error,
       confirm} when the choice throws work away and ``confirm`` isn't
       true, or {error, stale: true} when the question changed""")
@lan_rules.agent_action("squad_wake", started=lan_rules.answer_started)
def post_answer(req):
    p = _project(req, req.params["project"])
    body = req.body
    key = body.get("key")
    if not isinstance(key, str) or not key:
        raise HTTPError(400, "key is missing", field="key")
    if key.startswith(SETUP_PREFIX):
        lan_rules.loopback_only(req, "Use the board on this computer to manage sources.")
    if key.startswith(na.SKILL_PREFIX):
        # A saved job run's answer starts its runner: this computer only,
        # before any side effect (docs/skill-board.md, section 6).
        from pmtool.routes.skills import NETWORK_REFUSAL
        lan_rules.loopback_only(req, NETWORK_REFUSAL)
    seen = body.get("seen") if isinstance(body.get("seen"), dict) else None
    ids = body.get("images")
    if ids is not None and not (isinstance(ids, list) and all(
            isinstance(i, str) for i in ids)):
        raise HTTPError(400, "images must be a list of image ids",
                        field="images")
    try:
        out = na.answer(req.conn, p, key, body.get("answers"),
                        writer=text_mask.USER,
                        confirm=body.get("confirm") is True, seen=seen,
                        images=ids or None, **_ctx(req))
    except images.Refused as e:
        raise HTTPError(e.status, str(e), field="images") from None
    except na.NeedsConfirm as e:
        return 409, {"error": e.text, "confirm": e.text}, {}
    except na.Stale as e:
        return 409, {"error": str(e), "stale": True}, {}
    except skills.Conflict as e:  # a saved job run's slot or spend refusal
        return 409, {"error": str(e)}, {}
    if out.get("reader") == na.LEAD and out.get("squad"):
        # A stopped lead is woken by the write (docs/squad-messages.md,
        # section 12.2), as the thread's own answers route does.
        from pmtool import squad_reach
        out["lead"] = squad_reach.kick(req.conn, p, out["squad"])
        if out["lead"] == squad_reach.HELD:
            # Stopped on purpose: stored, not woken (the thread's line).
            out["held"] = squad_reach.HELD_NOTE
    out.pop("task", None)
    # The board gets how many images went, never their file paths.
    out["images"] = len(out.get("images") or ())
    return {"answer": out, "needs": _after_write(req, p)}


@route("POST", "needs/<project>/undo", doc="""{key: task:SLUG, rows? (as
       the answer's)}: take back
       your last answer on that task while its reader hasn't read it; 200
       {undo, images (the answer's images, drafts of the question
       again), needs, squad, lead (what it did for that squad's lead, as
       the answer's; both null when the PM reads it)}; 400 once it was
       read or the task moved""")
@lan_rules.agent_action("squad_wake", started=lan_rules.lead_woken)
def post_undo(req):
    p = _project(req, req.params["project"])
    key = req.body.get("key")
    if not isinstance(key, str) or not key.startswith("task:"):
        raise HTTPError(400, "key must be task:SLUG", field="key")
    out = na.undo(req.conn, p, key.split(":", 1)[1], writer=text_mask.USER)
    lead = squad = None
    if out.get("reader") == na.LEAD:
        from pmtool import squad_reach
        squad = out["squad"]
        lead = squad_reach.kick(req.conn, p, squad)
    return {"undo": out["undo"],
            "images": [images.board_shape(r) for r in out["images"]],
            "needs": _after_write(req, p), "squad": squad, "lead": lead}
