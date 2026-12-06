"""Start, stop and resume a squad's lead from the board, as you
(:mod:`pmtool.squad_actions`; README_AGENTS.md, "Launching leads").

``POST /api/squads/<project>/<name>/start|stop|resume`` run ``pm squad
launch|stop|resume NAME`` with no flags (the stored ones apply) in a
thread of the server, and answer at once: 202 ``{action, squad}`` while
it runs (``action.state``: ``starting`` or ``stopping``), 200 when it
finished within :data:`WAIT_S` (``running``, ``stopped``), 409 ``{error,
reason, fix, action}`` when it failed or was refused. The squad's row
(``GET /api/squads...``) carries the same ``lead_action`` afterwards,
and ``lead_controls``.

Who may: :func:`pmtool.lan_rules.may_start_agents`, the one rule for
every route that starts or stops an agent: the user at this computer and
a device that logged in through the network listener (docs/lan.md); an
action from such a device also logs a ``lan_action`` event. An unknown
project or squad is a 404; a field the route doesn't take is a 400."""

from pmtool import db, lan_rules, model_api, squad_actions as sa, squads
from pmtool.routes import HTTPError, route
from pmtool.routes.squads import board_rows

WAIT_S = 1.0   # how long a request waits for a quick answer


def _squad(req):
    p, name = req.params["project"], req.params["name"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    sq = squads.get_squad(req.conn, p, name)
    if sq is None:
        raise HTTPError(404, "no squad %r in project %r" % (name, p))
    return p, sq


def _message(body):
    m = body.get("message")
    if m is None or m == "":
        return None
    if not isinstance(m, str):
        raise HTTPError(400, "'message' must be text", field="message")
    if len(m) > sa.MESSAGE_MAX:
        raise HTTPError(400, "The message is too long (at most %d "
                        "characters)." % sa.MESSAGE_MAX, field="message")
    if any(ord(c) < 32 and c not in "\n\t" for c in m):
        raise HTTPError(400, "The message can't hold control characters.",
                        field="message")
    return m.strip() or None


def _row(req, project, name):
    rows = [r for r in board_rows(req, project, archived=True)
            if r["name"] == name]
    return sa.decorate(req.conn, project, rows, client=req)[0] \
        if rows else None


def _refused(req, p, name, status, reason, why, action=None, fix=None,
             act=None, held=None):
    body = sa.failed(reason, why, name, act, held=held)
    if fix:
        body["fix"] = fix
    body = {"error": body["text"], "reason": reason, "why": body["why"],
            "fix": body["fix"], "action": action, "squad": _row(req, p, name)}
    return status, body, None


def _act(req, action):
    p, sq = _squad(req)
    body = req.body or {}
    model_api._check_fields(body, ("message",) if action == "resume" else ())
    message = _message(body) if action == "resume" else None
    name = sq["name"]
    try:
        dev = lan_rules.device(req)
        rec, thread = sa.start(req.server, p, sq, action, message,
                               device=lan_rules.public(dev) if dev else None)
    except squads.Archived as e:
        return _refused(req, p, name, 409, "archived", str(e), act=action)
    except sa.Refusal as e:
        return _refused(req, p, name, 409, e.reason, e.why, fix=e.fix,
                        act=action)
    except sa.Busy as e:
        return _refused(req, p, name, 409, "busy", str(e), action=e.action,
                        act=action, held=e.held)
    except db.Conflict as e:
        return _refused(req, p, name, 409, "busy", str(e), act=action,
                        held=getattr(e, "info", None))
    thread.join(WAIT_S)
    row = _row(req, p, name)
    out = (row or {}).get("lead_action") or sa.in_progress(rec)
    if out.get("state") in ("starting", "stopping"):
        return 202, {"action": out, "squad": row}, None
    if out.get("ok") is False:
        return 409, {"error": out.get("text"), "reason": out.get("reason"),
                     "why": out.get("why"), "fix": out.get("fix"),
                     "action": out, "squad": row}, None
    return 200, {"action": out, "squad": row}, None


_SHAPE = """202 ``{action: {action, state: starting|stopping, ok: null,
       started, text}, squad (the row)}`` while it runs, 200 ``{action
       (state running|stopped, ok, pid, text, ...), squad}`` when done
       within a second, 409 ``{error (a sentence to show), reason, why
       (the CLI's sentence), fix (a command, or null), action, squad}``;
       loopback clients only"""


@route("POST", "squads/<project>/<name>/start",
       doc="""{}: start the squad's lead as you (``pm squad launch NAME``,
       its stored flags, no cost cap unless one is stored); """ + _SHAPE)
@lan_rules.agent_action("squad_start")
def post_start(req):
    return _act(req, "start")


@route("POST", "squads/<project>/<name>/resume",
       doc="""{message?}: resume the stopped lead as you (``pm squad
       resume NAME``; ``message``, at most 2000 characters, goes in its
       prompt after a fixed line); """ + _SHAPE)
@lan_rules.agent_action("squad_resume")
def post_resume(req):
    return _act(req, "resume")


@route("POST", "squads/<project>/<name>/stop",
       doc="""{}: stop the lead as you (``pm squad stop NAME``: SIGINT,
       then SIGTERM and SIGKILL; its workers' uncommitted work stays in
       their worktrees, tasks in progress stay in progress); idempotent:
       a lead that wasn't running gives ``action.was_running: false``; """
       + _SHAPE)
@lan_rules.agent_action("squad_stop")
def post_stop(req):
    return _act(req, "stop")
