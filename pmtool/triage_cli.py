"""``pm triage``: the queue of problems found outside a task's scope
(:mod:`pmtool.triage`). Workers and the PM file findings with ``pm triage
add``; the PM (or the user, on the board's Triage page) accepts each into
a task, declines it with a reason, marks it a duplicate of a task, or
snoozes it. Decisions made here are recorded as the PM's."""

from pmtool import cli, db, text_mask, triage

BY = "pm"


def _id(text):
    s = str(text).strip().lstrip("#")
    if not s.isdigit() or int(s) < 1:
        raise ValueError("invalid triage item id %r" % (text,))
    return int(s)


def cmd_add(ctx, args):
    ctx.require_project()
    writer = text_mask.cli_writer(args.source)
    d = triage.add_item(ctx.conn, ctx.project, args.title, args.detail,
                        source=args.source,
                        from_task=cli._slug(args.from_task)
                        if args.from_task else None,
                        labels=cli._label_args(args.label),
                        priority=args.priority, writer=writer)
    text_mask.cli_warn(writer, args.title, args.detail)
    return d, "filed to triage: " + triage.fmt_item(d)


def cmd_list(ctx, args):
    ctx.require_project()
    items = triage.list_items(ctx.conn, ctx.project, args.status)
    data = {"project": ctx.project, "status": args.status, "items": items,
            "counts": triage.counts(ctx.conn, ctx.project)}
    if not items:
        return data, "nothing in triage%s" % (
            "" if args.status == "all" else " (%s)" % args.status)
    return data, "\n".join(triage.fmt_item(d) for d in items)


def cmd_show(ctx, args):
    ctx.require_project()
    d = triage.get_item(ctx.conn, ctx.project, _id(args.id))
    return d, triage.fmt_full(d)


def cmd_accept(ctx, args):
    ctx.require_project()
    labels = None
    if args.label:
        item = triage.get_item(ctx.conn, ctx.project, _id(args.id))
        labels = item["labels"] + cli._label_args(args.label)
    out = triage.accept(ctx.conn, ctx.project, _id(args.id), slug=args.slug,
                        title=args.title, priority=args.priority,
                        sprint=args.sprint, labels=labels,
                        parent=cli._slug(args.parent) if args.parent
                        else None, by=BY)
    return out, "accepted #%d as %s" % (out["item"]["id"],
                                        cli.fmt_task(out["task"],
                                                     sprint=True))


def cmd_decline(ctx, args):
    ctx.require_project()
    d = triage.decline(ctx.conn, ctx.project, _id(args.id), args.reason,
                       by=BY)
    from pmtool import ref_fence
    return d, "declined #%d: %s" % (d["id"], ref_fence.quote(d["reason"],
                                                               200))


def cmd_duplicate(ctx, args):
    ctx.require_project()
    out = triage.duplicate(ctx.conn, ctx.project, _id(args.id),
                           cli._slug(args.slug), by=BY)
    text = "marked #%d a duplicate of %s" % (out["item"]["id"],
                                             out["task"]["slug"])
    if out["comment"]:
        text += " (its detail was added to %s as a comment)" \
            % out["task"]["slug"]
    return out, text


def cmd_snooze(ctx, args):
    ctx.require_project()
    d = triage.snooze(ctx.conn, ctx.project, _id(args.id), args.until, by=BY)
    return d, "snoozed #%d until %s" % (d["id"],
                                        triage.until_text(d["snoozed_until"]))


def cmd_reopen(ctx, args):
    ctx.require_project()
    d = triage.reopen(ctx.conn, ctx.project, _id(args.id), by=BY)
    return d, "reopened #%d" % d["id"]


def register(subparsers):
    p = cli.add_command(subparsers, "triage", None,
                        "the queue of problems found outside a task's scope")
    tsub = p.add_subparsers(dest="triage_cmd", metavar="COMMAND")
    tsub.required = True

    a = cli.add_command(tsub, "add", cmd_add, "file a finding to triage")
    a.add_argument("title")
    a.add_argument("--detail", required=True,
                   help="what is wrong and how to see it")
    a.add_argument("--from", dest="from_task", metavar="SLUG",
                   help="the task it was found during")
    a.add_argument("--label", action="append", default=[], metavar="L",
                   help="label (repeatable, or a,b)")
    a.add_argument("--priority", choices=db.PRIORITIES,
                   help="suggested priority")
    a.add_argument("--source", choices=("worker", "pm", "qa"), default="pm",
                   help="who found it (default: pm)")

    ls = cli.add_command(tsub, "list", cmd_list, "list triage items")
    ls.add_argument("--status", choices=triage.STATUSES + ("all",),
                    default="new", help="default: new")

    s = cli.add_command(tsub, "show", cmd_show, "one triage item")
    s.add_argument("id")

    ac = cli.add_command(tsub, "accept", cmd_accept,
                         "make a backlog task from the item")
    ac.add_argument("id")
    ac.add_argument("--slug", help="the task's slug (default: from the "
                                   "title)")
    ac.add_argument("--title", help="the task's title (default: the item's)")
    ac.add_argument("--priority", choices=db.PRIORITIES,
                    help="default: the suggested priority, else P2")
    ac.add_argument("--sprint", metavar="NAME",
                    help="put it in this sprint (default: unscheduled)")
    ac.add_argument("--label", action="append", default=[], metavar="L",
                    help="add a label (repeatable; the item's labels and "
                         "'triaged' are always kept)")
    ac.add_argument("--parent", metavar="SLUG", help="make it a sub-task")

    de = cli.add_command(tsub, "decline", cmd_decline, "decline the item")
    de.add_argument("id")
    de.add_argument("--reason", required=True, help="why it is declined")

    du = cli.add_command(tsub, "duplicate", cmd_duplicate,
                         "mark the item a duplicate of a task")
    du.add_argument("id")
    du.add_argument("slug", metavar="SLUG")

    sn = cli.add_command(tsub, "snooze", cmd_snooze,
                         "hide the item until a time or the next sprint")
    sn.add_argument("id")
    sn.add_argument("--until", required=True, metavar="TIME",
                    help="2026-12-01T09:00:00Z, 2026-12-01, tomorrow, 4h, "
                         "2d or next-sprint")

    r = cli.add_command(tsub, "reopen", cmd_reopen,
                        "put the item back to new")
    r.add_argument("id")
