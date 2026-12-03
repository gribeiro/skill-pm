"""What a device on the network may do with the board (docs/lan.md, "What
a logged-in device can do"): the one rule for every route that starts or
stops an agent, and the list of what stays on this computer.

The user's decision (2026-11-30): a device that logged in with the
passcode acts as you, so it may start, resume and stop agents (a squad's
lead, the roadmap's product owner, the PM assistant, the Insights
analyst). They spend money and run commands on this computer, and the
connection is plain HTTP. What changes what runs on this computer (model
keys, plugins, hosts and the rest of :data:`LOOPBACK_ONLY`) stays with the
computer.

Routes use this module two ways:

* ``@agent_action(ACTION)`` right under ``@route`` on every route that
  starts or stops an agent: :func:`may_start_agents` decides (a client of
  the network listener without a live session gets 401, whatever let it
  past the gate), then the handler runs, then an action a network device
  got done logs one ``lan_action`` event naming the device: its address,
  browser and login time from the session record, never the passcode, the
  cookie or its hash.
* ``@settles(ACTION)`` on a route that only reads (or writes nothing
  that starts an agent) but settles a run that ended on its way, which can
  start that agent again (:mod:`pmtool.settle_starts`): the same rule and
  the same event, for each start a network device's read caused.
  :func:`agent_action` logs those too, after the route's own action.
* :func:`loopback_only` as the guard of each route in
  :data:`LOOPBACK_ONLY`.

``tests/test_lan_rules.py`` walks the real route table: every route that
starts or stops an agent carries the decorator, and every route with a
guard is in one list or the other; ``tests/test_lan_rules_reach.py`` walks
pmtool's call graph from each route to the places an agent is launched, so
a read that can start one carries it too. Standard library only."""

import functools
import sys
import time

from pmtool.routes import HTTPError

KIND = "lan_action"   # the event an action from a network device logs

# What a device that logged in with the passcode may start or stop: the
# action's name -> what the event says it did ({squad}: the route's).
ACTIONS = {
    "squad_start": "started the lead of squad {squad}",
    "squad_resume": "resumed the lead of squad {squad}",
    "squad_stop": "stopped the lead of squad {squad}",
    "squad_wake": "woke the lead of squad {squad} with a message",
    "squad_archive": "stopped the lead of squad {squad} to archive the squad",
    "roadmap_run": "started the roadmap's product owner",
    "insights_run": "started the Insights analyst",
    "insights_ask": "started the Insights analyst on a question",
    "assistant": "started the PM assistant on a request",
    # Started while a read settled a run that ended (pmtool/settle_starts.py)
    "assistant_nudge": "reminded the PM assistant to record its outcome",
    "roadmap_settle": "resumed the roadmap's product owner",
    "insights_ask_again": "started the Insights analyst again on a question",
}

# What stays on this computer: (method, route path, what it is). A path
# ending in "..." covers every depth below it (a plugin's own routes).
LOOPBACK_ONLY = (
    ("GET", "sources", "listing sources"),
    ("GET", "sources/<name>", "reading source status"),
    ("GET", "sources/<name>/show", "reading source protocols"),
    ("POST", "sources", "adding a folder source"),
    ("POST", "sources/<name>/pause", "pausing a source"),
    ("POST", "sources/<name>/resume", "resuming a source"),
    ("POST", "sources/<name>/approve", "approving a source"),
    ("DELETE", "sources/<name>", "removing a source"),
    ("POST", "skills/<project>", "adding saved jobs"),
    ("PATCH", "skills/<project>/jobs/<slug>", "editing saved jobs"),
    ("POST", "skills/<project>/jobs/<slug>/copy", "copying saved jobs"),
    ("DELETE", "skills/<project>/jobs/<slug>", "deleting saved jobs"),
    ("POST", "skills/<project>/jobs/<slug>/run",
     "starting saved job runs (an agent with your full access)"),
    ("POST", "skills/<project>/runs/<id>/stop", "stopping saved job runs"),
    ("POST", "skills/<project>/runs/<id>/undo", "undoing source run additions"),
    ("POST", "skills/<project>/runs/<id>/answer",
     "answering saved job runs (it starts the run again)"),
    ("PUT", "skills/<project>/jobs/<slug>/schedule", "saving saved job schedules"),
    ("DELETE", "skills/<project>/jobs/<slug>/schedule", "removing saved job schedules"),
    ("POST", "skills/<project>/jobs/<slug>/schedule/pause", "pausing a saved job schedule"),
    ("POST", "skills/<project>/jobs/<slug>/schedule/resume", "resuming a saved job schedule"),
    ("POST", "skills/<project>/jobs/<slug>/schedule/skip-next", "skipping a scheduled run"),
    ("POST", "skills/<project>/jobs/<slug>/schedule/run-now", "starting a scheduled run"),
    ("POST", "skills/<project>/drafts",
     "starting a saved job draft (it starts its assistant)"),
    ("POST", "skills/<project>/drafts/<id>/answers",
     "answering a saved job draft (it resumes its assistant)"),
    ("POST", "skills/<project>/drafts/<id>/retry",
     "trying a saved job draft again (it starts its assistant)"),
    ("POST", "skills/<project>/drafts/<id>/cancel",
     "stopping a saved job draft's assistant"),
    ("POST", "skills/<project>/drafts/<id>/save",
     "saving a saved job draft as a saved job"),
    ("DELETE", "skills/<project>/drafts/<id>", "discarding saved job drafts"),
    ("POST", "skill-scheduler/pause", "pausing all saved job schedules"),
    ("POST", "skill-scheduler/resume", "resuming all saved job schedules"),
    ("PUT", "models/<name>/key", "model API keys"),
    ("DELETE", "models/<name>/key", "model API keys"),
    ("PUT", "plugins/<name>", "turning plugins on or off"),
    ("POST", "x/<plugin>...", "a plugin's own writes"),
    ("PUT", "x/<plugin>...", "a plugin's own writes"),
    ("PUT", "projects/<name>/hosts", "the preferred PM host"),
    ("PUT", "projects/<name>/qa", "turning QA on or off (it makes a squad)"),
    ("PUT", "projects/<name>/qa-budget",
     "the QA budget (the cap on what each QA run spends)"),
    ("POST", "auto-update/check", "checking for and installing updates"),
    ("POST", "plugin-suggestions/<project>/answer",
     "answering plugin suggestions (Create files plugin work)"),
    ("POST", "model-discover/codex",
     "finding Codex's models (it starts the codex program)"),
    ("POST", "model-discover/codex/register", "registering Codex's models"),
)

# Routes a device may use, except on a model that runs a program with your
# full file and network access (the codex program or a command:
# :func:`runs_a_program`): adding one, changing one or making a model one,
# changing ``options.sandbox`` or ``options.command``, and testing one (the
# test starts the codex program). The handler calls :func:`program_model`.
LOOPBACK_ONLY_WHEN = (
    ("POST", "models", "adding a model that runs the codex program or a "
     "command"),
    ("POST", "models/<name>", "changing a model that runs the codex program "
     "or a command, or making a model run one"),
    ("POST", "models/<name>/test", "testing a model that runs the codex "
     "program (it starts it)"),
)
PROGRAM_TEXT = ("a model that runs the codex program or a command can only "
                "be added, changed or tested from this computer")
DISCOVER_TEXT = "Codex's models can only be found and registered from this "\
    "computer"
# The runner a model with none set gets (pmtool/worker_runtime.py
# DEFAULT_KIND, not imported: pm status reaches this module's importers).
_DEFAULT_KIND = {"anthropic": "claude", "openai": "codex",
                 "openai-compatible": "codex", "command": "command"}

# One line, for the docs, pm serve --lan, pm lan status and the login page.
DEVICE_CAN = ("A device that logs in acts as you: it can start, resume and "
              "stop agents, which spend money and run commands on this "
              "computer; it can't change model keys, plugins or hosts.")


def loopback_only_route(method, path):
    """The :data:`LOOPBACK_ONLY` entry for route ``method path``, or None."""
    for m, p, what in LOOPBACK_ONLY:
        if m == method and (p == path or (p.endswith("...") and (
                path == p[:-3] or path.startswith(p[:-3] + "/")))):
            return (m, p, what)
    return None


# ---------------------------------------------------------------- who

def on_network(req):
    """Whether ``req`` came in through the network listener (docs/lan.md),
    the loopback rule aside: a client whose socket peer is loopback is
    this computer's."""
    lan = getattr(req.server, "lan", None)
    if lan is None:
        return False
    if getattr(lan, "trust_loopback", False):
        from pmtool import lan_gate
        if lan_gate.is_loopback(req.client_address):
            return False
    return True


def device(req):
    """None for the user at this computer; the live session record
    (``{created, expires, addr, agent, pc}``) of a logged-in network
    device; HTTPError 401 for a network client without one."""
    if not on_network(req):
        return None
    from pmtool import lan_gate
    rec = lan_gate.current()
    if not rec or not rec.get("expires", 0) > time.time():
        raise HTTPError(401, lan_gate.NEED_LOGIN)
    return rec


def may_start_agents(req, action):
    """The one rule: may the client of ``req`` start or stop an agent
    (``action``, one of :data:`ACTIONS`)? Yes for the user at this
    computer and for a device that logged in with the passcode (the user's
    decision, 2026-11-30); 401 for a network client that didn't. Returns
    the device's session record, or None at this computer."""
    if action not in ACTIONS:
        raise ValueError("unknown agent action %r" % action)
    return device(req)


def allowed(req, action):
    """:func:`may_start_agents` as a yes or no, for what a page shows
    (``lead_controls``)."""
    try:
        may_start_agents(req, action)
    except HTTPError:
        return False
    return True


def loopback_only(req, text):
    """Guard: refuse (403 ``text``) a client of the network listener,
    logged in or not, and any client whose address isn't loopback."""
    from pmtool import model_api
    if on_network(req) or not model_api._loopback_client(req):
        raise HTTPError(403, text)


def this_computer(req):
    """Whether ``req`` would pass :func:`loopback_only` (for a page that
    hides what the server would refuse)."""
    from pmtool import model_api
    return not on_network(req) and model_api._loopback_client(req)


def runs_a_program(m):
    """Does model row (or fields) ``m`` start the codex program or a
    command when pm worker launch runs it: its runner, else its
    provider's default, is ``codex`` or ``command``, or it has
    ``options.command``?"""
    opts = m.get("options")
    if isinstance(opts, dict) and opts.get("command") is not None:
        return True
    kind = m.get("runner") or _DEFAULT_KIND.get(m.get("provider"))
    return kind in ("codex", "command")


def program_model(req, before, after=None):
    """For the :data:`LOOPBACK_ONLY_WHEN` routes: refuse (403
    :data:`PROGRAM_TEXT`) a client that isn't this computer when model
    ``before`` (None when adding) or the model it becomes, ``after``, runs
    a program, or the change touches ``options.sandbox`` or
    ``options.command``."""
    rows = [m for m in (before, after) if m is not None]
    hit = any(runs_a_program(m) for m in rows)
    if before is not None and after is not None:
        old = before.get("options") or {}
        new = after.get("options") or {}
        if isinstance(old, dict) and isinstance(new, dict):
            hit = hit or any(old.get(k) != new.get(k)
                             for k in ("sandbox", "command"))
    if hit:
        loopback_only(req, PROGRAM_TEXT)


def refuse_network(req, text):
    """The network half of :func:`loopback_only`, for a route whose own
    guard checks the address (the plugin routes)."""
    if on_network(req):
        raise HTTPError(403, text)


# ---------------------------------------------------------------- record

def public(rec):
    """What an event or a page may say about device session ``rec``."""
    created = rec.get("created")
    return {"addr": str(rec.get("addr") or "?")[:64],
            "browser": str(rec.get("agent") or "")[:120] or None,
            "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(
                created)) if isinstance(created, (int, float)) else None}


def _unpack(result):
    if isinstance(result, tuple):
        return result[0], result[1]
    return 200, result


def log(req, action, rec, squad=None):
    """Log the ``lan_action`` event: network device ``rec`` did ``action``
    (the route's project; ``squad``, default the route's); its id, or None
    when it couldn't be written (said on stderr: the action itself
    happened)."""
    from pmtool import db
    params = dict(req.params or {})
    body = req.body if isinstance(req.body, dict) else {}
    query = getattr(req, "query", None) or {}
    project = params.get("project") or body.get("project") or \
        query.get("project")
    squad = squad or params.get("name")
    data = {"action": action, "source": "network-device",
            "device": public(rec),
            "what": ACTIONS[action].format(squad=squad or "?")}
    if squad:
        data["squad"] = squad
    try:
        return db.log_event(req.conn, project or "", KIND, None, data)
    except Exception as e:  # noqa: BLE001 - never turn a done action into a 500
        sys.stderr.write("pm: could not log the network device's %s: %s\n"
                         % (action, e))
        return None


def agent_action(action, started=None):
    """Decorator, right under ``@route``, for a route that starts or stops
    an agent: :func:`may_start_agents` before the handler; after it, the
    ``lan_action`` event when a network device got it done: status below
    400 and, when given, ``started(req, body)`` says what started (None:
    nothing, as a message to a running lead; True: ``action``; or
    ``(action, squad)`` for a route that can start more than one kind)."""
    if action not in ACTIONS:
        raise ValueError("unknown agent action %r" % action)

    def wrap(fn):
        @functools.wraps(fn)
        def handler(req):
            from pmtool import settle_starts
            rec = may_start_agents(req, action)
            with settle_starts.collect() as settled:
                try:
                    result = fn(req)
                finally:
                    # What settling a run started happened, whatever the
                    # route answers.
                    if rec is not None:
                        for act in dict.fromkeys(settled):
                            log(req, act, rec)
            if rec is not None:
                status, body = _unpack(result)
                what = True if started is None or status >= 400 else \
                    started(req, body)
                if status < 400 and what:
                    act, squad = what if isinstance(what, tuple) else \
                        (action, None)
                    log(req, act, rec, squad)
            return result
        handler.agent_action = action
        return handler
    return wrap


def _nothing(req, body):
    return None


def settles(action):
    """Decorator, right under ``@route``, for a route that starts no
    agent itself but settles a run that ended on its way, which can start
    ``action`` again (:mod:`pmtool.settle_starts`): the one rule before
    the handler, and a ``lan_action`` event for each agent the settling
    started for a network device."""
    return agent_action(action, started=_nothing)


def lead_woken(req, body):
    """``started`` for the routes whose write may wake a stopped lead: the
    answer's ``lead`` says ``waking`` (the squad: the answer's, else the
    route's)."""
    if not isinstance(body, dict) or body.get("lead") != "waking":
        return None
    return ("squad_wake", body.get("squad") or (req.params or {}).get("name"))


def answer_started(req, body):
    """``started`` for an answer in Needs you: it resumed the PM assistant
    (a request's questions), or woke a stopped squad lead."""
    ans = body.get("answer") if isinstance(body, dict) else None
    if not isinstance(ans, dict):
        return None
    if ans.get("reader") == "assistant":
        return ("assistant", None)
    if ans.get("lead") == "waking":
        return ("squad_wake", ans.get("squad"))
    return None


def recent(conn, limit=10):
    """The newest ``lan_action`` events of every project, newest first."""
    import json
    out = []
    for row in conn.execute("SELECT id, ts, project, data FROM events WHERE"
                            " kind = ? ORDER BY id DESC LIMIT ?",
                            (KIND, int(limit))):
        try:
            d = json.loads(row[3] or "{}")
        except ValueError:
            d = {}
        out.append({"id": row[0], "time": row[1], "project": row[2],
                    "text": sentence(d), "action": d.get("action"),
                    "device": d.get("device")})
    return out


def sentence(d):
    """The Activity feed's sentence for a ``lan_action`` event (the same
    as static/lan-actions-feed.js)."""
    dev = d.get("device") if isinstance(d.get("device"), dict) else {}
    return "A device on your network (%s) %s" % (
        str(dev.get("addr") or "?"), str(d.get("what") or "did something"))
