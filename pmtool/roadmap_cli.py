"""``pm roadmap``: the project's roadmap ("Plan future sprints";
:mod:`pmtool.roadmap`, contract in ``docs/roadmap.md``)::

    pm roadmap show
    pm roadmap vision TEXT|-             (you; "" clears it, - reads stdin)
    pm roadmap say TEXT|-                (you, or the product owner run)
    pm roadmap ask --file F|--data JSON  (the product owner run)
    pm roadmap answer --file F|--data JSON   (you)
    pm roadmap item add TITLE [--goal T] [--rationale T] [--at N]
    pm roadmap item update ID [--title T] [--goal T] [--rationale T]
    pm roadmap item move ID --top|--to N|--up|--down|--before ID|--after ID
                         [--dry-run]     (you; a planned goal's sprint too)
    pm roadmap item move --undo [--dry-run]               (you)
    pm roadmap item remove ID | restore ID               (you)
    pm roadmap approve ID... | unapprove ID...           (you)
    pm roadmap ack ID... [--note TEXT]   (the PM; PM-only in pm_gate)
    pm roadmap ack --order [--note TEXT] (the PM: it saw the new run order)
    pm roadmap planned ID --sprint NAME  (the PM; PM-only in pm_gate)
    pm roadmap propose [MESSAGE]         (you: the product owner run;
                                          pmtool.roadmap_propose)

Who may run what comes from who the caller is (``roadmap.caller``), never
from a flag. Every command takes ``--json``. Standard library only.
"""

import sys

from pmtool import cli, ref_fence, roadmap as rm, text_mask
from pmtool.sprint_label import sprint_label


# ---------------------------------------------------------------- text

def _indent(text, pad="      "):
    return text.replace("\n", "\n" + pad)


def fmt_item(i, long=True):
    state = i["state"]
    if state == "planned":
        state = "planned as %s" % sprint_label(i["sprint"], lower=True)
        if i["sprint_status"] is None:
            state += " (deleted)"
    elif state == "approved":
        state = "approved, waiting for the PM" if i.get("pm_waiting") \
            else "approved, seen by the PM"
    head = "%s #%d [%s] %s  (proposed by %s%s)" % (
        "%2d." % i["position"] if i["position"] else "  -",
        i["id"], state, i["title"],
        "you" if i["proposed_by"] == rm.YOU else "the product owner",
        "; edited by %s" % ("you" if i["edited_by"] == rm.YOU
                            else "the product owner")
        if i["edited_by"] and i["edited_by"] != i["proposed_by"] else "")
    out = [head]
    if long and i["goal"]:
        out.append("      goal: " + _indent(i["goal"]))
    if long and i["rationale"]:
        out.append("      why: " + _indent(i["rationale"]))
    if long and not i.get("pm_waiting") and \
            (i.get("pm_ack") or {}).get("note"):
        out.append("      the PM: " + i["pm_ack"]["note"])
    pg = i.get("progress")
    if long and i["state"] == "planned" and pg:
        out.append("      tasks: %d/%d done%s" % (
            pg["done"], pg["total"], "" if not pg["shared_with"] else
            " (filed for this goal; its sprint is shared with %s)"
            % " and ".join("#%d" % n for n in pg["shared_with"])))
    return "\n".join(out)


def fmt_message(m):
    who = "you" if m["author"] == rm.YOU else "owner"
    if m["kind"] == "text":
        return ["  %s (%s): %s" % (who, m["created"], _indent(m["body"],
                                                             "    "))]
    d = m["data"] or {}
    if m["kind"] == "questions":
        out = ["  owner asked, round %s (%s):" % (d.get("round"),
                                                 m["created"])]
        for q in d.get("questions", []):
            out.append("    %s: %s [%s]" % (
                q["header"], q["question"],
                " / ".join(o["label"] for o in q["options"])))
        return out
    out = []
    for a in d.get("answers", []):
        picked = a["selected"] + (["Other: " + a["other"]] if a["other"]
                                  else [])
        out.append("  you answered %s: %s" % (a["header"],
                                              "; ".join(picked)))
    return out


def fmt_view(v):
    out = ["Roadmap of %s" % v["project"]]
    if v["vision"]:
        out.append("Vision (updated %s):" % v["vision_updated"])
        out.append("  " + _indent(v["vision"], "  "))
    else:
        out.append("Vision: none yet (pm roadmap vision TEXT, or the "
                   "board's Roadmap view)")
    if v["messages"]:
        out.append("Dialogue:")
        for m in v["messages"]:
            out += fmt_message(m)
    if v["questions"]:
        out.append("Waiting on your answers to round %d (pm roadmap answer "
                   "--data '{\"answers\": [...]}', or the board)"
                   % v["questions"]["round"])
    c = v["counts"]
    live = [i for i in v["items"] if i["state"] != "removed"]
    if live:
        out.append("Goals, in order (%d proposed, %d approved, %d planned):"
                   % (c["proposed"], c["approved"], c["planned"]))
        out += [fmt_item(i) for i in live]
    else:
        out.append("Goals: none yet")
    gone = [i for i in v["items"] if i["state"] == "removed"]
    if gone:
        out.append("Removed: " + "; ".join("#%d %s" % (i["id"], i["title"])
                                           for i in gone))
    from pmtool import roadmap_one_goal  # sprints holding two goals (old)
    shared = roadmap_one_goal.shared_text(v.get("shared_sprints"))
    if shared:
        out.append(shared)
    return "\n".join(out)


# ---------------------------------------------------------------- helpers

def _who(ctx, action):
    ctx.require_project()
    c = rm.caller(ctx.conn, ctx.project)
    return rm.check(c, ctx.project, action)


def _text(value):
    return sys.stdin.read() if value == "-" else value


def _writer(by):
    return text_mask.cli_writer() if by == rm.YOU else text_mask.AGENT


def _input(args):
    from pmtool import assistant
    if args.data is not None:
        return assistant.load_input(args.data)
    if args.file == "-":
        return assistant.load_input(sys.stdin.read())
    with open(args.file, encoding="utf-8") as f:
        return assistant.load_input(f.read())


def _with(ctx, key, value, text):
    return {key: value, "roadmap": rm.view(ctx.conn, ctx.project)}, text


# ---------------------------------------------------------------- commands

def cmd_show(ctx, args):
    by = _who(ctx, "show")
    from pmtool import roadmap_propose, roadmap_run
    v = rm.view(ctx.conn, ctx.project)
    # The product owner run's state (docs/roadmap.md, section 13); the run
    # itself reads it without settling its own end.
    v["run"] = roadmap_run.state(ctx.conn, ctx.project, hint=ctx.repo,
                                 reconcile_first=by != rm.OWNER)
    text = fmt_view(v) + "\n" + roadmap_propose.fmt_run(v["run"],
                                                        v["questions"])
    if by != rm.YOU:
        # The PM, a lead, a worker or the owner run reads text the product
        # owner run and the user wrote: inside a reference-data fence.
        from pmtool import ref_fence
        text = ref_fence.wrap(
            "Roadmap of %s" % v["project"], text.partition("\n")[2],
            "the vision, the dialogue and the goals as the user and the "
            "product owner run wrote them")
    return v, text


def cmd_vision(ctx, args):
    by = _who(ctx, "vision")
    text, writer = _text(args.text), _writer(by)
    v = rm.set_vision(ctx.conn, ctx.project, text, by=by, writer=writer)
    text_mask.cli_warn(writer, text)
    return v, ("vision cleared" if not v["vision"] else
               "vision saved (%d characters)" % len(v["vision"]))


def cmd_say(ctx, args):
    by = _who(ctx, "say")
    text, writer = _text(args.text), _writer(by)
    m = rm.say(ctx.conn, ctx.project, text, by=by, writer=writer)
    text_mask.cli_warn(writer, text)
    return _with(ctx, "message", m, "said in the roadmap dialogue "
                                    "(message %d)" % m["id"])


def cmd_ask(ctx, args):
    by = _who(ctx, "ask")
    m = rm.ask(ctx.conn, ctx.project, _input(args), by=by)
    return _with(ctx, "message", m, "asked round %d of questions; end your "
                                    "turn now" % m["data"]["round"])


def cmd_answer(ctx, args):
    by = _who(ctx, "answer")
    m = rm.answer(ctx.conn, ctx.project, _input(args), by=by,
                  writer=_writer(by))
    return _with(ctx, "message", m, "answered round %d of questions (pm "
                                    "roadmap propose sends your answers to "
                                    "the product owner)"
                 % m["data"]["round"])


def cmd_item_add(ctx, args):
    by = _who(ctx, "add")
    writer = _writer(by)
    it = rm.add_item(ctx.conn, ctx.project, args.title, goal=args.goal,
                     rationale=args.rationale, by=by, writer=writer,
                     at=args.at)
    text_mask.cli_warn(writer, args.title, args.goal, args.rationale)
    return _with(ctx, "item", it, "added roadmap item #%d at position %d: %s"
                 % (it["id"], it["position"],
                    ref_fence.quote(it["title"], 200)))


def cmd_item_update(ctx, args):
    by = _who(ctx, "update")
    fields = {k: getattr(args, k) for k in ("title", "goal", "rationale")
              if getattr(args, k) is not None}
    if not fields:
        raise ValueError("nothing to change: give --title, --goal or "
                         "--rationale")
    writer = _writer(by)
    it = rm.update_item(ctx.conn, ctx.project, args.id, by=by,
                        writer=writer, **fields)
    text_mask.cli_warn(writer, *fields.values())
    return _with(ctx, "item", it, "updated roadmap item #%d" % it["id"])


def cmd_item_move(ctx, args):
    by = _who(ctx, "move")
    from pmtool import roadmap_order, roadmap_order_text
    if args.undo:
        if args.id is not None or _where(args):
            raise ValueError("--undo takes no goal or place: it puts back "
                             "the order from before the latest move")
        mv = roadmap_order.undo(ctx.conn, ctx.project, by=by,
                                dry_run=args.dry_run)
    else:
        if args.id is None:
            raise ValueError("name the goal to move (pm roadmap item move "
                             "ID --top), or give --undo")
        where = _where(args)
        if len(where) != 1:
            raise ValueError("give one of --top, --to N, --up, --down, "
                             "--before ID or --after ID")
        mv = roadmap_order.move(ctx.conn, ctx.project, args.id, by=by,
                                dry_run=args.dry_run, **where)
    out = {"item": mv["item"], "move": mv}
    if not args.dry_run:
        out["roadmap"] = rm.view(ctx.conn, ctx.project)
    return out, roadmap_order_text.fmt_move(mv)


def _where(args):
    out = {}
    if args.top:
        out["top"] = True
    if args.to is not None:
        out["to"] = args.to
    if args.up or args.down:
        out["by_step"] = -1 if args.up else 1
    if args.before is not None:
        out["before"] = args.before
    if args.after is not None:
        out["after"] = args.after
    return out


def cmd_item_remove(ctx, args):
    by = _who(ctx, "remove")
    it = rm.remove_item(ctx.conn, ctx.project, args.id, by=by)
    return _with(ctx, "item", it, "removed roadmap item #%d (pm roadmap item "
                 "restore %d brings it back)" % (it["id"], it["id"]))


def cmd_item_restore(ctx, args):
    by = _who(ctx, "restore")
    it = rm.restore_item(ctx.conn, ctx.project, args.id, by=by)
    return _with(ctx, "item", it, "restored roadmap item #%d as proposed, at "
                 "position %d" % (it["id"], it["position"]))


def cmd_approve(ctx, args):
    by = _who(ctx, "approve")
    items = rm.approve(ctx.conn, ctx.project, args.ids, by=by)
    return _with(ctx, "items", items, "approved %s" % ", ".join(
        "#%d" % i["id"] for i in items))


def cmd_unapprove(ctx, args):
    by = _who(ctx, "unapprove")
    items = rm.unapprove(ctx.conn, ctx.project, args.ids, by=by)
    return _with(ctx, "items", items, "back to proposed: %s" % ", ".join(
        "#%d" % i["id"] for i in items))


def cmd_ack(ctx, args):
    by = _who(ctx, "ack")
    if not args.ids and not args.order:
        raise ValueError("give the approved goals' ids, or --order for the "
                         "roadmap's new order")
    if args.order:  # the user changed the sprints' order (section 16)
        from pmtool import roadmap_order_pm
        if args.ids:
            raise ValueError("--order acknowledges the order, not goals: "
                             "run pm roadmap ack ID... on its own")
        s, wrote = roadmap_order_pm.ack(ctx.conn, ctx.project,
                                        note=args.note or "", by=by)
        return ({"order": s, "acknowledged": wrote,
                 "roadmap": rm.view(ctx.conn, ctx.project)},
                roadmap_order_pm.fmt_ack(s, wrote))
    items = rm.ack(ctx.conn, ctx.project, args.ids, note=args.note or "",
                   by=by)
    return _with(ctx, "items", items, "acknowledged %s: no longer waiting "
                 "on the PM; still to plan (roadmap_to_plan) until pm "
                 "roadmap planned ID --sprint NAME" % ", ".join(
                     "#%d" % i["id"] for i in items))


def cmd_planned(ctx, args):
    by = _who(ctx, "planned")
    it = rm.mark_planned(ctx.conn, ctx.project, args.id, args.sprint, by=by)
    return _with(ctx, "item", it, "roadmap item #%d planned as %s" % (
        it["id"], sprint_label(it["sprint"], lower=True)))


# ---------------------------------------------------------------- parser

def _json_args(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", metavar="PATH",
                   help="JSON file ('-' reads stdin)")
    g.add_argument("--data", metavar="JSON", help="the JSON itself")


def register(sub):
    p = cli.add_command(sub, "roadmap", None,
                        "the roadmap: your vision, the product owner's "
                        "proposed sprint goals, and what you approved")
    rsub = p.add_subparsers(dest="roadmap_cmd", metavar="COMMAND",
                            required=True)
    cli.add_command(rsub, "show", cmd_show,
                    "the vision, the dialogue and the goals in order")
    v = cli.add_command(rsub, "vision", cmd_vision,
                        "you: set the vision (\"\" clears it)")
    v.add_argument("text", help="the vision ('-' reads stdin)")
    s = cli.add_command(rsub, "say", cmd_say,
                        "you or the product owner run: a message in the "
                        "dialogue")
    s.add_argument("text", help="the message ('-' reads stdin)")
    a = cli.add_command(rsub, "ask", cmd_ask,
                        "product owner run only: multiple-choice questions "
                        "for the user")
    _json_args(a)
    an = cli.add_command(rsub, "answer", cmd_answer,
                         "you: answer the product owner's pending questions")
    _json_args(an)

    it = cli.add_command(rsub, "item", None, "the proposed sprint goals")
    isub = it.add_subparsers(dest="item_cmd", metavar="ACTION",
                             required=True)
    ad = cli.add_command(isub, "add", cmd_item_add,
                         "propose a sprint goal (last, or at --at N)")
    ad.add_argument("title")
    ad.add_argument("--goal", default="", help="what the sprint delivers")
    ad.add_argument("--rationale", default="", help="why, and why then")
    ad.add_argument("--at", type=int, default=None, metavar="N",
                    help="position (default: last)")
    up = cli.add_command(isub, "update", cmd_item_update,
                         "change a goal's title, goal or rationale")
    up.add_argument("id")
    up.add_argument("--title")
    up.add_argument("--goal")
    up.add_argument("--rationale")
    mv = cli.add_command(isub, "move", cmd_item_move,
                         "you: reorder a goal that has not started; a "
                         "planned goal's sprint moves with it")
    mv.add_argument("id", nargs="?")
    g = mv.add_mutually_exclusive_group()
    g.add_argument("--top", action="store_true",
                   help="first among the goals that have not started")
    g.add_argument("--to", type=int, metavar="N", help="to position N")
    g.add_argument("--up", action="store_true", help="one place up")
    g.add_argument("--down", action="store_true", help="one place down")
    g.add_argument("--before", metavar="ID", help="just before goal ID")
    g.add_argument("--after", metavar="ID", help="just after goal ID")
    g.add_argument("--undo", action="store_true",
                   help="put back the order from before the latest move")
    mv.add_argument("--dry-run", action="store_true",
                    help="show the new order, the sprints that change "
                         "places and the warnings; change nothing")
    rmv = cli.add_command(isub, "remove", cmd_item_remove,
                          "you: remove a proposed or approved goal (kept, "
                          "restorable)")
    rmv.add_argument("id")
    rs = cli.add_command(isub, "restore", cmd_item_restore,
                         "you: bring a removed goal back as proposed")
    rs.add_argument("id")

    ap = cli.add_command(rsub, "approve", cmd_approve,
                         "you: approve goals, so the PM plans them")
    ap.add_argument("ids", nargs="+", metavar="ID")
    un = cli.add_command(rsub, "unapprove", cmd_unapprove,
                         "you: take approvals back (to proposed)")
    un.add_argument("ids", nargs="+", metavar="ID")
    ak = cli.add_command(rsub, "ack", cmd_ack,
                         "the PM: it has seen approved goals and will plan "
                         "them, or (--order) the user's new run order (they "
                         "stop waking it)")
    ak.add_argument("ids", nargs="*", metavar="ID")
    ak.add_argument("--order", action="store_true",
                    help="the user moved goals and the sprints' run order "
                         "changed: you saw the new order and follow it")
    ak.add_argument("--note", default="", metavar="TEXT",
                    help="what you will do and when, shown to the user on "
                         "the goal (with --order: on the Roadmap)")
    pl = cli.add_command(rsub, "planned", cmd_planned,
                         "the PM: an approved goal became this sprint")
    pl.add_argument("id")
    pl.add_argument("--sprint", required=True, metavar="NAME")
    from pmtool import roadmap_propose
    roadmap_propose.add_to(rsub)
