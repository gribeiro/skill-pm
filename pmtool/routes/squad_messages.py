"""``/api/squads/<project>/<name>/messages``: a squad's message thread
from the board (:mod:`pmtool.squad_messages`; contract in
``docs/squad-messages.md``). The board reads and writes as you (the
user): text is stored as typed (the page checks it with ``POST
/api/secret-check`` first), event data is masked. A ``GET`` never moves
a read mark; ``POST .../read`` does. The PM and the lead write through
``pm squad say|ask``, never this API, so there is no route for ``ask``.
Every write returns ``{<what changed>, thread}`` with the whole thread
(the ``GET``'s body). Bad values -> 400, an unknown project or squad ->
404."""

from pmtool import db, lan_rules, squad_messages as sm, squads, text_mask
from pmtool.routes import HTTPError, route


def _squad(req):
    p, name = req.params["project"], req.params["name"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    try:
        sq = sm.get(req.conn, p, name)
    except KeyError as e:
        raise HTTPError(404, e.args[0]) from None
    return p, sq["name"]


def _fields(body, allowed):
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise HTTPError(400, "unknown field(s): %s (allowed: %s)"
                        % (", ".join(unknown), ", ".join(allowed)))
    return body


def _int(value, key):
    if value is None or value == "":
        return None
    if isinstance(value, str):
        if not value.isdigit():
            raise HTTPError(400, "%r must be a whole number" % key,
                            field=key)
        return int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise HTTPError(400, "%r must be a whole number" % key, field=key)
    return value


def _view(req, p, name, **kw):
    from pmtool import squad_reach
    v = squad_reach.extend(req.conn, p, sm.view(req.conn, p, name, **kw))
    v["caller"] = sm.YOU
    return v


def _do(req, p, name, key, fn, *args, kick=False, **kw):
    try:
        out = fn(req.conn, p, name, *args, **kw)
    except sm.Refused as e:
        raise HTTPError(403, str(e)) from None
    except squads.Archived as e:
        raise HTTPError(409, str(e)) from None
    lead = None
    if kick:
        # A stopped lead is woken by the write itself, detached
        # (docs/squad-messages.md, section 12.2). Its answer is what the
        # board says after sending: "waking" before the wake shows in the
        # thread's own `lead`.
        from pmtool import squad_reach
        lead = squad_reach.kick(req.conn, p, name)
    res = {key: out, "thread": _view(req, p, name)}
    if kick:
        res["lead"] = lead
        if lead == squad_reach.HELD:
            # Stopped on purpose: stored, not woken (section 12.9); the
            # thread shows this line under the message.
            res["held"] = squad_reach.HELD_NOTE
    return res


@route("GET", "squads/<project>/<name>/messages", query="after=&limit=",
       doc="""``pm squad thread NAME --json`` as you, without marking it
       read: ``{project, squad, messages: [{id, author (you, pm, lead),
       kind (text, question, answer), body, data, created}], total,
       last_id, question (the lead's round waiting on you, or null),
       reads: {you, pm, lead}, unread: {you, pm, lead}, caller}``;
       ``after``: only newer ids, ``limit``: only the newest N""")
def get_thread(req):
    p, name = _squad(req)
    try:
        return _view(req, p, name, after=_int(req.query.get("after"),
                                              "after"),
                     limit=_int(req.query.get("limit"), "limit"))
    except ValueError as e:
        raise HTTPError(400, str(e)) from None


@route("POST", "squads/<project>/<name>/messages", doc="""{body}: your
       message in the squad's thread; 201 + {message, thread, lead (what the write did
       for the lead: none, running, waking, stopped, unreachable, held,
       or null), held (the line to show when the lead was stopped on
       purpose: stored, not woken)}""")
@lan_rules.agent_action("squad_wake", started=lan_rules.lead_woken)
def post_message(req):
    p, name = _squad(req)
    body = _fields(req.body, ("body",))
    if not isinstance(body.get("body"), str) or not body["body"].strip():
        raise HTTPError(400, "Write a message.", field="body")
    return 201, _do(req, p, name, "message", sm.say, body["body"],
                    by=sm.YOU, writer=text_mask.USER, kick=True), None


@route("POST", "squads/<project>/<name>/answers", doc="""{answers:
       [{selected: [label], other}], images?}, one answer per question of
       the lead's open round; ``images``: ids of the round's drafts
       (``squad:NAME``, at most 6, in order), tied to the answer; 201 +
       {message, thread, images (how many went), lead (what the write did
       for the lead: none, running, waking, stopped, unreachable, held,
       or null), held (the line to show when the lead was stopped on
       purpose: stored, not woken)}; 400 an image that isn't one of the
       round's drafts (nothing is answered)""")
@lan_rules.agent_action("squad_wake", started=lan_rules.lead_woken)
def post_answers(req):
    from pmtool import answer_images, images
    p, name = _squad(req)
    body = _fields(req.body, ("answers", "images"))
    try:
        ids = answer_images.ids_of(body.get("images"))
    except ValueError as e:
        raise HTTPError(400, str(e), field="images") from None
    try:
        out = _do(req, p, name, "message", sm.answer, body.get("answers"),
                  by=sm.YOU, writer=text_mask.USER, images=ids, kick=True)
    except images.Refused as e:
        raise HTTPError(e.status, str(e), field="images") from None
    # The board gets how many images went, never their file paths.
    out["images"] = len(images.of_squad_message(
        req.conn, out["message"]["id"])) if ids else 0
    return 201, out, None


@route("POST", "squads/<project>/<name>/read", doc="""{upto?}: you have
       read the thread up to message ``upto`` (default: the newest; a
       mark never moves back); {reads, thread}""")
def post_read(req):
    p, name = _squad(req)
    body = _fields(req.body, ("upto",))
    upto = body.get("upto")
    if upto is not None and (isinstance(upto, bool) or
                             not isinstance(upto, int) or upto < 0):
        raise HTTPError(400, "'upto' must be a message id", field="upto")
    return _do(req, p, name, "reads", sm.mark_read, sm.YOU, upto)


@route("GET", "squad-messages/<project>", doc="""every squad's thread in
       brief: ``{project, squads: [{squad, total, last_id, unread: {you,
       pm, lead}, question}], questions}`` (``questions``: squads with a
       round waiting on you)""")
def get_summary(req):
    p = req.params["project"]
    if db.get_project(req.conn, p) is None:
        raise HTTPError(404, "unknown project %r" % p)
    return sm.summary(req.conn, p)
