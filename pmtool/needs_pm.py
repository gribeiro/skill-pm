"""What is waiting on the PM right now, in one cheap check.

The PM is an agent session: it reads the board only when it runs a
command, and while it waits on background workers it doesn't run at all.
So what the user sent from the board (requests 19 and after waited about
an hour and a half, until a worker landed) has to reach the PM through
what it runs anyway, and through ``pm request wait``
(:mod:`pmtool.request_wait`), which a waiting PM leaves running in the
background so its exit wakes the session.

:func:`check` is the rule, one place: ``{count, requests, from_user,
roadmap_to_plan}``, empty (``count`` 0) when nothing waits.

* ``requests``: requests waiting on the PM (:mod:`pmtool.request_waiting`:
  no PM message newer than the rest of the thread), oldest first, with
  ``reason``, ``since``, ``minutes`` and ``goal`` (a goal to plan as a
  sprint that the PM hasn't acknowledged yet). A reply or an ack clears
  one, so a PM that acks at once is never woken twice for it.
* ``from_user``: backlog tasks labelled ``from-user`` that no worker ran
  and that are in no sprint (filed for the user, not planned in yet).
  Ones already planned into a sprint are started in turn (``pm next``),
  so they don't count: they would keep the PM's wait returning at once.
* ``roadmap_to_plan``: approved roadmap goals waiting on the PM
  (:func:`pmtool.roadmap_handoff.unacknowledged`): ``{id, title,
  position, approved_at, pm_waiting, pm_ack}``. ``pm roadmap ack ID`` (or
  ``pm roadmap planned``) clears one for
  :data:`pmtool.roadmap.ACK_FRESH_MINUTES`; the user approving it again,
  editing it or deleting its sprint makes it count again at once
  (docs/roadmap.md, section 14).

* ``roadmap_order``: the user moved planned goals and the sprints' run
  order changed since the PM last acknowledged it
  (:func:`pmtool.roadmap_order_pm.for_needs_pm`): ``[{since,
  next_sprint, next_sprint_before, pairs, moved_at, event, moves, item,
  text}]``. ``pm roadmap ack --order`` clears it; an undo that restores
  the order the PM knew does too; it never expires (docs/roadmap.md,
  section 16).

* ``squads``: squads whose lead wrote messages in their thread that the
  PM hasn't read (:func:`pmtool.squad_reach.for_pm`): ``{squad, unread,
  first, last}``. Reading the thread as the PM (``pm squad thread
  NAME``) clears one (docs/squad-messages.md, section 12.7).

* ``answers``: the user's answers to questions in Needs you that the PM
  hasn't read (:func:`pmtool.needs_ask.unread_for_pm`): ``{task, title,
  question, choice, text, since, ...}``. ``pm task answers`` as the PM
  marks them read (docs/needs-you.md).

* ``idle_slots``: worker slots free while tasks are ready
  (:func:`pmtool.idle_slots.entry`): one ``{max_workers, running, free,
  ready, ready_here, ready_in_planned_sprints, stale_runs, hold, ...}``.
  Starting workers clears it; ``pm pm hold --reason`` turns it into the
  hold's line (``hold`` set, ``counts: false``: shown, not waiting).
  ``pm request wait`` returns for it only after a grace period and once
  per situation (:func:`pmtool.idle_slots.wake`).

* ``workers_ended``: workers started with ``pm worker launch`` that ended
  with work or a failure for the PM (:func:`pmtool.workers_ended.for_needs_pm`):
  ``{slug, run, model, runner, status, exit_code, commits, transcript,
  task_status}`` (older open runs omit ``task_status``).
  ``pm request wait`` returns once per ended worker
  (:func:`pmtool.workers_ended.gate`).

An item with ``counts: false`` is shown and not counted in ``count``.

Each kind is one entry of :data:`KINDS`: add a kind by adding a function
there, nothing else changes: the text of every decorated command and of
``pm request wait`` shows a kind without words of its own from its data
(:func:`other_kinds`), and ``--json`` has every kind's list. Acknowledged goals still to plan are not in
it: the PM said when it will plan them (``goals_to_plan`` and
``roadmap_to_plan`` in ``pm status`` keep them in view).

:func:`decorate` adds ``needs_pm`` to the output of the commands the PM
runs between its steps (:data:`COMMANDS`: ``pm status``, ``pm next``,
``pm review``, ``pm merge``, ``pm run finish``, ``pm orient``): a top-level JSON field
and a first text line, only when something waits, and only for the PM
session or the user (:func:`for_pm`). :func:`pm_checked` is the single
place that says "the PM just looked" (for ``request-wait-on-board``'s
record of the PM's last check). Standard library only.
"""

import sqlite3

from pmtool import db, request_waiting

# Handlers (pm_gate.handler_name) whose output leads with needs_pm.
COMMANDS = (
    "pmtool.milestone_cli.cmd_status",  # pm status (wrapped by milestones)
    "pmtool.cli.cmd_status",
    "pmtool.cli.cmd_next",
    "pmtool.cli.cmd_review",
    "pmtool.cli.cmd_merge",
    "pmtool.runs_cli.cmd_run_finish",
    "pmtool.cli.cmd_orient",
)


def _requests(conn, project, hint, data):
    if data and isinstance(data.get("requests_waiting"), dict):
        w = data["requests_waiting"]  # pm status computed it already
    else:
        from pmtool import assistant
        # Cheap when nothing waits: the assistant's live runs are read
        # (an ended one may start waiting), then one SQL statement; views
        # are built only for the requests that wait.
        w = assistant.waiting_summary(conn, project, hint=hint)
    now = db.now()
    out = []
    for r in w["requests"]:
        out.append({"id": r["id"], "reason": r["reason"], "since": r["since"],
                    "minutes": request_waiting.minutes_since(r["since"], now),
                    "body": r["body"],
                    "goal": (r.get("goal") or {}).get("title")})
    return out


def _from_user(conn, project, hint, data):
    if data and isinstance(data.get("from_user_unstarted"), list):
        tasks = data["from_user_unstarted"]
    else:
        tasks = request_waiting.unstarted_from_user(conn, project)
    return [t for t in tasks if not t.get("sprint")]


def _roadmap_to_plan(conn, project, hint, data):
    """Approved roadmap goals waiting on the PM: not acknowledged (``pm
    roadmap ack``), or acknowledged more than
    :data:`pmtool.roadmap.ACK_FRESH_MINUTES` ago and still not planned,
    read from the database by every caller (``pm status`` passes its own
    ``roadmap_to_plan``, read in the same command). One statement when no
    goal is approved. A freshly acknowledged goal drops out, or ``pm request
    wait`` would return at once until it is planned."""
    from pmtool import roadmap_handoff
    if data and isinstance(data.get("roadmap_to_plan"), list):
        # pm status read it from the database a moment ago, in this same
        # command (roadmap_handoff.to_plan, with pm_waiting).
        items = data["roadmap_to_plan"]
    elif conn.execute("SELECT 1 FROM roadmap_items WHERE project = ? AND"
                      " state = 'approved' LIMIT 1",
                      (project,)).fetchone() is None:
        return []  # the usual case: one statement
    else:
        items = request_waiting.roadmap_to_plan(conn, project)
    return [{k: g.get(k) for k in ("id", "title", "position", "approved_at",
                                   "pm_waiting", "pm_ack")}
            for g in roadmap_handoff.unacknowledged(items)]


def _roadmap_order(conn, project, hint, data):
    """The user changed the sprints' run order (moved a planned goal) and
    the PM hasn't acknowledged it (``pm roadmap ack --order``):
    :func:`pmtool.roadmap_order_pm.for_needs_pm`, one statement when
    nothing moved. Never expires."""
    from pmtool import roadmap_order_pm
    return roadmap_order_pm.for_needs_pm(conn, project)


def _squads(conn, project, hint, data):
    """Squads whose lead wrote something the PM hasn't read: one
    statement."""
    from pmtool import squad_reach
    return squad_reach.for_pm(conn, project)


def _idle_slots(conn, project, hint, data):
    """Worker slots free while tasks are ready: three statements."""
    from pmtool import idle_slots
    return idle_slots.for_needs_pm(conn, project)


def _workers_ended(conn, project, hint, data):
    """Launched workers that ended, their run still open: no statement
    when no worker ended (a stat of each running one's exit file)."""
    from pmtool import workers_ended
    return workers_ended.for_needs_pm(conn, project)


def _answers(conn, project, hint, data):
    """The user's answers in Needs you the PM hasn't read: one statement
    when nobody ever answered."""
    from pmtool import needs_ask
    return needs_ask.unread_for_pm(conn, project)


# (key, function(conn, project, hint, data) -> list), in report order.
KINDS = (
    ("answers", _answers),
    ("requests", _requests),
    ("from_user", _from_user),
    ("roadmap_to_plan", _roadmap_to_plan),
    ("roadmap_order", _roadmap_order),
    ("squads", _squads),
    ("idle_slots", _idle_slots),
    ("workers_ended", _workers_ended),
)


def check(conn, project, hint=None, data=None):
    """What waits on the PM (module docstring). ``data``: a ``pm status``
    output that already has ``requests_waiting`` and the rest, reused
    instead of asking again. Reads only."""
    out = {"count": 0}
    for key, fn in KINDS:
        items = fn(conn, project, hint, data)
        out[key] = items
        out["count"] += sum(1 for i in items if not (
            isinstance(i, dict) and i.get("counts") is False))
    return out


def shown(n):
    """Whether ``n`` has anything to show: something waits, or an item
    that is shown without waiting (a stated hold of idle slots)."""
    return bool(n and (n.get("count") or n.get("idle_slots")))


# The kinds summary_line and pm request wait's text have their own words
# for; any other kind in KINDS is shown by other_kinds, from the data.
WORDED = ("answers", "requests", "from_user", "roadmap_to_plan",
          "roadmap_order", "squads", "idle_slots", "workers_ended")


def other_kinds(n):
    """``[(kind, items)]``: the kinds in ``n`` that have items and no words
    of their own (:data:`WORDED`), in ``n``'s order: a kind added to
    :data:`KINDS` is shown before anyone writes words for it."""
    return [(k, v) for k, v in (n or {}).items()
            if k != "count" and k not in WORDED and isinstance(v, list) and v]


def kind_label(kind):
    return str(kind).replace("_", " ")


def item_text(item):
    """One short phrase for an item of a kind with no words of its own."""
    if isinstance(item, dict):
        for key in ("title", "slug", "name", "squad", "summary", "text",
                    "body", "id"):
            if item.get(key) not in (None, ""):
                return " ".join(str(item[key]).split())[:120]
    return " ".join(str(item).split())[:120]


# Each kind's text, decided once (fence-agent-text-in-status-lines): the
# fields of its items that someone other than pm wrote, which the text an
# agent reads quotes (pmtool.ref_fence.quote), and what the rest is. A
# kind added to KINDS without a decision here fails
# tests/test_status_line_fence.py; until then other_kinds quotes all of
# an undecided kind's text.
TEXT_DECISIONS = {
    "answers": (("question", "words"), "the task's slug (checked)"),
    "requests": (("goal", "body"), "the id, the minutes and the reason "
                 "(pm's own words, request_waiting.reason)"),
    "from_user": (("title",), "the slug (checked); the title only in pm "
                  "request wait"),
    "roadmap_to_plan": (("title",), "the goal's id"),
    "roadmap_order": (("next_sprint", "next_sprint_before", "pairs",
                       "text"), "the time and the move's event id; sprint "
                      "names go through ref_fence.ident (roadmap_order_pm."
                      "text)"),
    "squads": ((), "the squad's name (a checked slug) and message ids"),
    "idle_slots": (("hold",), "counts, checked task slugs and times; the "
                   "hold's reason is quoted (idle_slots.held_line)"),
    "workers_ended": ((), "the task's slug (checked), run, worker and task "
                      "status, exit code, commit count and transcript path "
                      "are pm's; "
                      "the model and runner, read from the worker's state "
                      "file, go through ref_fence.ident (workers_ended."
                      "line)"),
}


def item_quote(item, user=None):
    """:func:`item_text`, quoted for an agent reader."""
    from pmtool import ref_fence
    return ref_fence.quote(item_text(item), user=user)


def summary_line(n, user=None):
    """One line, for a command's first line of text: what waits and what
    to do now. Empty when nothing waits. Text others wrote is quoted for
    an agent reader (:data:`TEXT_DECISIONS`); ``user``: the reader is the
    user (default :func:`pmtool.ref_fence.for_user`)."""
    if not shown(n):
        return ""
    from pmtool import idle_slots, ref_fence
    if user is None:
        user = ref_fence.for_user()
    held = [idle_slots.held_line(e, user=user)
            for e in n.get("idle_slots", []) if e.get("hold")]
    if not n.get("count"):
        return " ".join(held)
    q = lambda s: ref_fence.quote(s, user=user)  # noqa: E731
    bits, todo = [], []
    if n.get("answers"):
        todo.append("read the user's answers (pm task answers) and act on "
                    "each")
    if n.get("requests"):
        todo.append("reply or ack each request now (pm request reply|ack ID)")
    if n.get("from_user"):
        todo.append("plan each task into a sprint")
    if n.get("roadmap_to_plan"):
        todo.append("ack each roadmap goal now (pm roadmap ack ID --note "
                    "\"when you'll plan it\")")
    if n.get("roadmap_order"):
        from pmtool import roadmap_order_pm
        todo.append(roadmap_order_pm.TODO)
    if n.get("squads"):
        todo.append("read each squad's thread (pm squad thread NAME) and "
                    "answer the lead there (pm squad say NAME \"...\")")
    idle = [e for e in n.get("idle_slots", []) if not e.get("hold")
            and e.get("counts") is not False]
    todo.extend(idle_slots.todos(idle))  # once, however many pools
    if n.get("workers_ended"):
        from pmtool import workers_ended
        todo.append(workers_ended.TODO)
    from pmtool import needs_ask
    for a in n.get("answers", []):
        bits.append(needs_ask.line(a, user=user))
    for r in n.get("requests", []):
        what = "goal to plan: %s" % q(r["goal"]) if r.get("goal") \
            else r["reason"]
        bits.append("request #%d (%s; %d min)" % (r["id"], what,
                                                 r.get("minutes", 0)))
    for t in n.get("from_user", []):
        bits.append("task %s filed for the user, in no sprint" % t["slug"])
    for g in n.get("roadmap_to_plan", []):
        title = g.get("title") if isinstance(g, dict) else None
        bits.append("roadmap goal %s approved by the user, to plan" % (
            "#%s %s" % (g.get("id"), q(title)) if title else "#%s" % (
                g.get("id") if isinstance(g, dict) else g)))
    for o in n.get("roadmap_order", []):
        from pmtool import roadmap_order_pm
        bits.append(roadmap_order_pm.text(o, user=user))
    for s in n.get("squads", []):
        bits.append("the lead of squad %s wrote %d message%s you haven't read"
                    % (s["squad"], s["unread"],
                       "" if s["unread"] == 1 else "s"))
    for e in idle:
        bits.append(idle_slots.facts(e))
    for w in n.get("workers_ended", []):
        from pmtool import workers_ended
        bits.append(workers_ended.line(w, user=user))
    for kind, items in other_kinds(n):
        bits.append("%s: %s" % (kind_label(kind), ", ".join(
            item_quote(i, user=user) for i in items)))
        todo.append("handle each %s" % kind_label(kind))
    todo = "; ".join(todo) or "handle each"
    line = ("Waiting on the PM, handle first: %s. %s, then go on."
            % ("; ".join(bits), todo[0].upper() + todo[1:]))
    if held:
        line += " " + " ".join(held)
    if not user and "“" in line:
        line += " " + ref_fence.QUOTED
    return line


def for_pm(conn, project, environ=None):
    """``"user"``, ``"pm"`` or None: whether this process gets
    ``needs_pm`` (the user at a terminal, or the PM session; with hosts
    off, a test or temp database, any host session counts as the PM, as
    ``pm kb outcome --author pm`` does). Squad leads, pm worker runs, the
    request assistant, the product owner run and a host's sub-agents
    don't: they can't reply to a request."""
    from pmtool import hosts
    role = hosts.role_of(environ)
    if role == "user":
        return "user"
    if role != "host":
        return None
    if not hosts.names_parent(environ) and not hosts.active(environ):
        # No parent named: resolve() can't make it a sub-agent, so its
        # session id (checked by hosts.detect) changes nothing here.
        return "pm"
    actor = hosts.resolve(conn, project, hosts.detect(environ))
    if actor["role"] != "host":
        return None  # a sub-agent
    if not hosts.active(environ):
        return "pm"
    role = hosts.get_role(conn, project)
    if role is None:
        return "pm"  # nobody holds the role: PM-only commands run too
    return "pm" if hosts.whoami(role, actor)["is_pm"] else None


def pm_checked(conn, project, n):
    """The PM just looked at what waits on it (``n``: :func:`check`'s
    result). Records the time of the PM's last check through
    :func:`pmtool.request_waiting.note_pm_check`, which counts only the
    session holding the PM role, writes at most once a minute and never
    raises."""
    request_waiting.note_pm_check(conn, project)


def _project(ctx):
    try:
        project = ctx.project
    except Exception:
        return None
    if not project:
        return None
    try:
        ok = ctx.conn.execute("SELECT 1 FROM projects WHERE name = ?",
                              (project,)).fetchone()
    except sqlite3.Error:
        return None
    return project if ok else None


def decorate(ctx, args, data, text, handler):
    """``(data, text)`` of one of :data:`COMMANDS` with ``needs_pm`` in
    front when something waits on the PM and the caller is the PM or the
    user; unchanged otherwise. Never fails the command it decorates."""
    if handler not in COMMANDS or not isinstance(data, dict):
        return data, text
    if getattr(args, "all", False) or getattr(args, "squads", False):
        return data, text  # pm status --all / --squads: no one project
    try:
        project = _project(ctx)
        if project is None:
            return data, text
        who = for_pm(ctx.conn, project)
        if who is None:  # a squad lead sees its own squad's idle slots
            from pmtool import idle_slots
            return idle_slots.decorate_lead(ctx, project, data, text)
        n = check(ctx.conn, project, hint=getattr(ctx, "repo", None),
                  data=data if "requests_waiting" in data else None)
        if who == "pm":
            pm_checked(ctx.conn, project, n)
    except Exception:  # a broken check must not hide the command's result
        return data, text
    if not shown(n):
        return data, text
    if "needs_pm" not in data:
        data = dict(data, needs_pm=n)
    line = summary_line(n)
    return data, (line + "\n" + text) if text else line
