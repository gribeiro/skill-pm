"""``pm request``: requests from the user to the PM ("Ask the PM").

``add`` files one (and starts the PM assistant, :mod:`pmtool.assistant`,
unless ``--no-assistant``); ``list [--open|--waiting] [--limit N]`` (every
request unless ``--limit``; ``more`` counts the ones left out) and ``show``
read them (and notice finished assistant runs); ``wait`` blocks until
something waits on the PM (:mod:`pmtool.request_wait`); ``reply``, ``ack``
and ``close`` are the PM's. ``--open`` (``--waiting``) lists every request waiting on the
PM, whatever its status (:mod:`pmtool.request_waiting`): until the PM
replies, acknowledges or closes it.
``close N --status planned --sprint NAME`` ties a goal request (a big
goal the assistant handed over: :mod:`pmtool.request_goal`) to the sprint
the PM planned it into, with its tasks (``--task``, or the sprint's tasks
tied to the request: filed by its assistant or with ``pm task add ...
--request N``; with none, the close is refused).
``ask`` and ``result`` are for the assistant only: they take JSON
(``--file F``, ``--file -`` for stdin, or ``--data JSON``) validated
against the board's schemas. Standard library only.
"""

import json
import sys

from pmtool import assistant, cli, db, request_waiting, requests_store as rs
# text_mask: imported in cmd_add (pm request wait reads only)
from pmtool import ref_fence, request_goal, request_wait
from pmtool.sprint_label import sprint_label

CLOSE_STATUSES = ("planned", "declined", "answered")
ACK_TEXT = "The PM has seen this and is on it."


def _id(text):
    try:
        n = int(str(text).lstrip("#"))
    except ValueError:
        raise ValueError("invalid request id %r" % (text,)) from None
    if n < 1:
        raise ValueError("invalid request id %r" % (text,))
    return n


def _view(ctx, rid):
    ctx.require_project()
    return assistant.view(ctx.conn, ctx.project, rid, hint=ctx.repo)


def _short(text, n=72):
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def fmt_row(r, user=None):
    """A request on a few lines. An agent reads the request, and what the
    assistant made of it, quoted (pmtool/ref_fence.py)."""
    if user is None:
        user = ref_fence.for_user()
    q = (lambda x: x) if user else (  # noqa: E731
        lambda x: ref_fence.quote(x, 300, user=False))
    body = (json.dumps(_short(r["body"]), ensure_ascii=False) if user
            else ref_fence.quote(_short(r["body"]), 300, user=False))
    line = "#%d  %-8s  %s  %s" % (r["id"], r["status"], r["label"], body)
    if r["understood"]:
        line += "\n    understood: " + q(r["understood"])
    if r.get("goal") and not r.get("plan"):
        line += "\n    goal to plan as a sprint: " + q(r["goal"]["title"])
    if r.get("plan"):
        line += "\n    planned as %s" % sprint_label(ref_fence.name(
            r["plan"]["sprint"], user=user), lower=True)
    for i in r["instructions"]:
        line += "\n    instruction: " + q(i)
    if r["tasks"]:
        line += "\n    tasks: " + ", ".join(r["tasks"])
    if r["failure"]:
        line += "\n    assistant failed: " + q(r["failure"])
    if r.get("waiting_on_pm"):
        line += "\n    waiting on the PM since %s: %s" % (
            r["waiting_since"], r["waiting_reason"])
    return line


def _with_images(ctx, v):
    """``v``'s messages with ``images`` (absolute paths: the CLI's reader
    is the user or an agent, never the board) on each that has any."""
    from pmtool import image_delivery
    msgs = v.get("messages") or []
    got = image_delivery.of_request_messages(ctx.conn, ctx.project,
                                             [m["id"] for m in msgs])
    for m in msgs:
        if got.get(m["id"]):
            m["images"] = got[m["id"]]
    return v


def _image_lines(m):
    from pmtool import image_delivery
    return ["    image: " + image_delivery.line(i)
            for i in m.get("images") or ()]


def fmt_view(v):
    req = v["request"]
    out = ["request #%d (%s): %s" % (req["id"], req["status"], v["label"]),
           "  created %s, updated %s" % (req["created"], req["updated"]),
           "  body: " + req["body"].replace("\n", "\n        ")]
    res = v["result"]
    if res:
        out.append("  understood: " + res["understood"])
        out += ["  instruction: " + i for i in res["instructions"]]
        if res["answer"]:
            out.append("  answer: " + res["answer"])
        out += ["  assumption: " + a for a in res["assumptions"]]
        g = res.get("goal")
        if g:
            out.append("  goal to plan as a sprint: " + g["title"])
            if g["outcome"]:
                out.append("    outcome: " + g["outcome"])
            out += ["    outline: " + x for x in g["outline"]]
            out += ["    constraint: " + x for x in g["constraints"]]
    p = v.get("plan")
    if p:
        out.append("  planned as %s (%s, %s): %s" % (
            sprint_label(p["sprint"], lower=True),
            "%s sprint" % p["sprint_status"] if p["sprint_status"]
            else "sprint deleted",
            "made for this request" if p["new_sprint"] else "existing",
            ", ".join(p["task_slugs"]) or "no tasks"))
    for t in v["tasks"]:
        out.append("  task %s: %s" % (t["slug"], "%s [%s, %s]" % (
            t["title"], t["priority"], t["status"]) if t["exists"]
            else "(dropped)"))
    if v["questions"]:
        out.append("  waiting on the user's answer to round %d:"
                   % v["questions"]["round"])
        out += ["    %s: %s" % (q["header"], q["question"])
                for q in v["questions"]["questions"]]
    if v["failure"]:
        out.append("  assistant failed: " + v["failure"]["message"])
    for m in v["messages"]:
        if m["kind"] in ("text", "close"):
            out.append("  %s (%s): %s" % (m["author"], m["created"],
                                          m["body"]))
        elif m["kind"] == "answers":
            for a in m["data"]["answers"]:
                picked = a["selected"] + (["Other: " + a["other"]]
                                          if a["other"] else [])
                out.append("  you answered %s: %s"
                           % (a["header"], "; ".join(picked)))
            out += _image_lines(m)
    if v["cost_usd"] is not None:
        out.append("  assistant: $%.4f, %d turns" % (v["cost_usd"],
                                                     v["turns"]))
    if v["pm_waiting"]:
        out.append("  waiting on the PM since %s: %s (pm request reply %d "
                   "TEXT, or ack %d, clears it)" % (
                       v["pm_waiting"]["since"], v["pm_waiting"]["reason"],
                       req["id"], req["id"]))
    out.append("  next: " + v["next"])
    return "\n".join(out)


def cmd_add(ctx, args):
    from pmtool import text_mask
    ctx.ensure_project()
    writer = text_mask.cli_writer()
    v = assistant.submit(ctx.conn, ctx.project, args.text, hint=ctx.repo,
                         assistant=not args.no_assistant, writer=writer,
                         insight=args.insight)
    text_mask.cli_warn(writer, args.text)
    return v, "filed request #%d: %s" % (v["request"]["id"], v["label"])


def cmd_list(ctx, args):
    ctx.require_project()
    if args.open and args.limit is not None:
        raise ValueError("--limit doesn't go with --open: --open lists "
                         "every request waiting on the PM")
    if args.open:
        # Every request waiting on the PM, oldest first and with no limit;
        # runs that ended are noticed first (a failure waits too).
        rows = [assistant.row(v) for v in assistant.waiting_views(
            ctx.conn, ctx.project, hint=ctx.repo)]
        more = 0
    else:
        # Every request by default (the board's Requests panel says "pm
        # request list shows them all"); --limit N keeps the newest N and
        # says how many it left out.
        if args.limit is not None and args.limit < 1:
            raise ValueError("--limit must be at least 1")
        total = len(rs.list_requests(ctx.conn, ctx.project, args.status))
        rows = [assistant.row(v) for v in assistant.list_views(
            ctx.conn, ctx.project, args.status, hint=ctx.repo,
            limit=args.limit)]
        more = total - len(rows)
    text = "\n".join(fmt_row(r) for r in rows) or (
        "no requests waiting on the PM" if args.open else "no requests")
    if more:
        text += ("\n\n%d older request%s not listed: raise --limit (now %d) "
                 "or drop it to list them all." % (
                     more, "" if more == 1 else "s", args.limit))
    return {"project": ctx.project, "open": bool(args.open),
            "waiting": bool(args.open), "requests": rows,
            "more": more}, text


def cmd_show(ctx, args):
    v = _with_images(ctx, _view(ctx, _id(args.id)))
    from pmtool import ref_fence
    if ref_fence.for_user():
        return v, fmt_view(v)
    # An agent (the PM, a lead, a worker) reads what the user, the request
    # assistant and the PM wrote: inside a reference-data fence, and the
    # sentence about the images after it when an answer has any.
    text = ref_fence.wrap(
        "Request #%d" % v["request"]["id"], fmt_view(v),
        "the request as the user, the request assistant and the PM wrote "
        "it")
    if any(m.get("images") and m["kind"] == "answers"
           for m in v.get("messages") or ()):
        from pmtool import image_delivery
        text += "\n" + image_delivery.SENTENCE
    return v, text


def cmd_reply(ctx, args):
    rid = _id(args.id)
    ctx.require_project()
    rs.add_message(ctx.conn, ctx.project, rid, args.text, author="pm")
    rs.update_request(ctx.conn, ctx.project, rid, reply=args.text)
    v = _view(ctx, rid)
    return v, "replied to request #%d" % rid


def cmd_ack(ctx, args):
    """A reply that just says the PM has seen it (TEXT optional)."""
    args.text = args.text or ACK_TEXT
    v, _ = cmd_reply(ctx, args)
    return v, "acknowledged request #%d" % v["request"]["id"]


def cmd_close(ctx, args):
    rid = _id(args.id)
    ctx.require_project()
    # task_slugs is read, extended and written back: one write
    # transaction, so a close can't drop the tasks of a result filed
    # at the same moment (or the other way round).
    with db.write_tx(ctx.conn):
        req = rs.get_request(ctx.conn, ctx.project, rid, messages=True)
        slugs, named = list(req["task_slugs"]), []
        for s in args.task:
            t = cli._get_task(ctx, s)
            if t["slug"] not in named:
                named.append(t["slug"])
        plan = None
        if args.sprint is not None:
            if args.status != "planned":
                raise ValueError("--sprint goes with --status planned")
            # The plan message stops the request waiting too (via "close").
            plan = request_goal.record_plan(ctx.conn, ctx.project, rid,
                                            args.sprint, named)
            named = plan["tasks"]
        slugs += [x for x in named if x not in slugs]
        if plan is None and request_waiting.is_waiting(
                dict(req, status="new"), req["messages"]):
            # Closing is an answer too: say so in the thread, so the
            # request stops waiting on the PM and the user sees it was
            # heard.
            rs.add_message(ctx.conn, ctx.project, rid, "Closed as %s%s." % (
                args.status,
                " (tasks: %s)" % ", ".join(slugs) if slugs else ""),
                author="pm", via="close")
        # via="close": the close logs its request_update (its feed row and
        # Inbox item) even when the status stays the same, e.g. closing as
        # planned a request the assistant already planned.
        rs.update_request(ctx.conn, ctx.project, rid, status=args.status,
                          task_slugs=slugs, via="close", extra={
                              "sprint": plan["sprint"],
                              "tasks": plan["tasks"]} if plan else None)
    v = _view(ctx, rid)
    if plan:
        return v, "closed request #%d as planned: %s, %s" % (
            rid, sprint_label(plan["sprint"], lower=True),
            ", ".join(plan["tasks"]) or "no tasks")
    return v, "closed request #%d as %s" % (rid, args.status)


def _input(args):
    if args.data is not None:
        return assistant.load_input(args.data)
    if args.file == "-":
        return assistant.load_input(sys.stdin.read())
    with open(args.file, encoding="utf-8") as f:
        return assistant.load_input(f.read())


def cmd_ask(ctx, args):
    rid = _id(args.id)
    ctx.require_project()
    from pmtool import question_images as qi
    data = _input(args)
    out, shots = qi.ask_with(
        ctx.conn, ctx.project, args.image, "assistant", "request_question",
        lambda: assistant.record_questions(ctx.conn, ctx.project, rid, data),
        lambda o: {"request_message_id": o["message"],
                   "event": qi.message_event(ctx.conn, ctx.project,
                                             "request_message",
                                             o["message"])},
        hint=ctx.repo)
    out["images"] = shots
    return out, ("recorded round %d of questions on request #%d%s; end your "
                 "turn now" % (out["round"], rid, qi.with_words(len(shots))))


def cmd_result(ctx, args):
    rid = _id(args.id)
    ctx.require_project()
    out = assistant.record_result(ctx.conn, ctx.project, rid, _input(args))
    return out, "recorded the result of request #%d (status %s)" % (
        rid, out["status"])


def _json_args(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", metavar="PATH",
                   help="JSON file ('-' reads stdin)")
    g.add_argument("--data", metavar="JSON", help="the JSON itself")


def register(sub):
    p = cli.add_command(sub, "request", None,
                        "requests from the user to the PM (Ask the PM)")
    rsub = p.add_subparsers(dest="request_cmd", metavar="COMMAND",
                            required=True)
    a = cli.add_command(rsub, "add", cmd_add,
                        "file a request and start the PM assistant on it")
    a.add_argument("text")
    a.add_argument("--no-assistant", dest="no_assistant",
                   action="store_true",
                   help="just store it for the PM")
    a.add_argument("--insight", metavar="ID", help="asks about Insights "
                   "finding ID (as pm insights --json gives it); pm "
                   "insights then shows the request and the PM's reply "
                   "under that finding")
    l = cli.add_command(rsub, "list", cmd_list, "list requests, newest "
                                                 "first")
    g = l.add_mutually_exclusive_group()
    g.add_argument("--open", "--waiting", dest="open", action="store_true",
                   help="every request waiting on the PM, whatever its "
                        "status, oldest first, with why")
    g.add_argument("--status", choices=rs.STATUSES)
    l.add_argument("--limit", type=int, default=None, metavar="N",
                   help="only the newest N, N >= 1, and say how many more "
                        "there are (default: every request)")
    s = cli.add_command(rsub, "show", cmd_show,
                        "a request with its thread, result and tasks")
    s.add_argument("id")
    r = cli.add_command(rsub, "reply", cmd_reply,
                        "the PM's reply (shown on the board)")
    r.add_argument("id")
    r.add_argument("text")
    k = cli.add_command(rsub, "ack", cmd_ack,
                        "acknowledge a request (a short reply; it stops "
                        "waiting on the PM)")
    k.add_argument("id")
    k.add_argument("text", nargs="?", default=None)
    c = cli.add_command(rsub, "close", cmd_close, "close a request")
    c.add_argument("id")
    c.add_argument("--status", required=True, choices=CLOSE_STATUSES)
    c.add_argument("--task", action="append", default=[], metavar="SLUG",
                   help="a task it became (repeatable)")
    c.add_argument("--sprint", metavar="NAME",
                   help="with --status planned: the sprint a goal request "
                        "was planned into (its tasks: --task, or the "
                        "sprint's tasks filed with pm task add --request N)")
    request_wait.add_parser(rsub, cli.add_command)
    k = cli.add_command(rsub, "ask", cmd_ask, "assistant only: ask the user "
                                              "multiple-choice questions")
    k.add_argument("id")
    _json_args(k)
    k.add_argument("--image", action="append", default=[], metavar="PATH",
                   help="an image to show with the questions (PNG, JPEG, "
                        "WebP or GIF; repeat for up to 6): from the "
                        "project's repository, a worktree or the temp "
                        "folder, never from a pm home")
    t = cli.add_command(rsub, "result", cmd_result,
                        "assistant only: record what it did")
    t.add_argument("id")
    _json_args(t)
