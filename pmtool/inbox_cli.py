"""``pm inbox``: what happened that matters to you, as the board's Inbox.

The items come from :mod:`pmtool.inbox_feed` (the same function as ``GET
/api/inbox``), so the CLI and the board agree; read and snooze state is the
database's (:mod:`pmtool.inbox`)::

    pm inbox [--unread] [--snoozed] [--tasks] [--limit N] [--json]

It prints the board's sections: Waiting on you, Failures and QA bugs,
Results (one roll-up per sprint for merged tasks), then the summary line
of everything else. ``--json``: ``{sections: [{id, title, count, unread,
items}], summary: {total, days, counts, text, title}, waiting, items,
unread, ...}`` (see ``inbox_feed.inbox``)
    pm inbox read KEY|--all [--unread]
    pm inbox snooze KEY --until TIME|--until-change|--clear
    pm inbox seen

Listing does not mark anything read. Standard library only.
"""

from datetime import datetime, timedelta, timezone

from pmtool import cli, inbox as store, inbox_feed, ref_fence


def _project(ctx):
    ctx.require_project()
    return ctx.project


def _snoozed(i):
    if not i["snoozed"]:
        return ""
    return "  (snoozed%s)" % (
        "" if i["snoozed_until"] == inbox_feed.UNTIL_CHANGE
        else " until " + i["snoozed_until"])


def fmt_item(i, members=False):
    """An item. Its title and summary are sentences with others' words in
    them (a task's title, a request, a lead's question): an agent reads
    each whole sentence quoted (pmtool/ref_fence.py)."""
    user = ref_fence.for_user()
    q = (lambda x: x) if user else (  # noqa: E731
        lambda x: ref_fence.quote(x, 200, user=False))
    mark = "*" if i["unread"] else " "
    title = q(i["title"])
    if i.get("new_count"):
        title += " (%d new)" % i["new_count"]
    head = "%s %s  %s%s" % (mark, i["time"], title, _snoozed(i))
    out = "%s\n    %s\n    key: %s" % (head, q(i["summary"]), i["key"])
    for m in (i.get("members") or ()) if members else ():
        out += "\n      %s %s%s" % (m["task"], q(m["title"]),
                                     "  (warnings)" if m["warnings"] else "")
    return out


def _no_waiting_line(data, args):
    """What to say when the page has no Waiting on you section, agreeing
    with the header's count: nothing waits, or what waits is filtered off
    the page (read, with --unread; past --limit). None: say nothing (the
    snoozed listing doesn't show what waits)."""
    if args.snoozed:
        return None
    if not data["waiting"]:
        return "Nothing is waiting on you."
    n = data["waiting"]
    what = "1 item waits" if n == 1 else "%d items wait" % n
    if args.unread:
        return ("%s on you, already read: run pm inbox without --unread "
                "to see %s." % (what, "it" if n == 1 else "them"))
    return "%s on you, past --limit %d." % (what, args.limit)


def cmd_list(ctx, args):
    p = _project(ctx)
    if args.limit < 1:
        raise ValueError("--limit must be at least 1")
    data = inbox_feed.inbox(ctx.conn, p, unread=args.unread,
                            limit=args.limit, snoozed=args.snoozed)
    lines = ["%d waiting on you, %d unread%s" % (
        data["waiting"], data["unread"],
        ", %d snoozed" % data["snoozed"] if data["snoozed"] else "")]
    if not any(s["id"] == inbox_feed.WAITING for s in data["sections"]):
        line = _no_waiting_line(data, args)
        if line:
            lines += ["", line]
    for sec in data["sections"]:
        # The count is of the section's items; with --unread, its unread.
        count = ("%d unread" % sec["unread"] if args.unread
                 else "%d" % sec["count"])
        lines += ["", "%s (%s):" % (sec["title"], count)]
        lines += [fmt_item(i, args.tasks) for i in sec["items"]]
    if data["more"]:
        lines += ["", "More items than shown: raise --limit (now %d)."
                  % args.limit]
    if not args.snoozed:
        s = data["summary"]
        lines += ["", "%s: %s" % (s["title"][0].upper() + s["title"][1:],
                                  s["text"])]
    elif not data["items"]:
        lines.append("Nothing snoozed.")
    return data, "\n".join(lines)


def cmd_read(ctx, args):
    p = _project(ctx)
    read = not args.unread
    if args.all == bool(args.key):
        raise ValueError("pass an item KEY or --all")
    if args.all:
        keys = inbox_feed.read_all(ctx.conn, p, read)
    else:
        inbox_feed.set_read(ctx.conn, p, args.key, read)
        keys = [args.key]
    word = "read" if read else "unread"
    return {"read": read, "keys": keys}, (
        "marked %d item(s) %s" % (len(keys), word))


def _until(text):
    """A UTC time from ``--until``: a timestamp, or ``1h`` / ``30m`` /
    ``2d`` from now."""
    s = str(text).strip()
    units = {"m": "minutes", "h": "hours", "d": "days"}
    if s[:-1].isdigit() and s[-1:] in units:
        t = datetime.now(timezone.utc) + timedelta(
            **{units[s[-1]]: int(s[:-1])})
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")
    return s


def cmd_snooze(ctx, args):
    p = _project(ctx)
    picked = [x for x in (args.until, args.until_change, args.clear) if x]
    if len(picked) != 1:
        raise ValueError("pass one of --until TIME, --until-change or "
                         "--clear")
    until = None if args.clear else (
        None if args.until_change else _until(args.until))
    state = inbox_feed.snooze(ctx.conn, p, args.key, until=until,
                              until_change=args.until_change)
    if args.clear:
        text = "%s: no longer snoozed" % args.key
    elif args.until_change:
        text = "%s: snoozed until it changes" % args.key
    else:
        text = "%s: snoozed until %s" % (args.key, until)
    return {"key": args.key, "state": state}, text


def cmd_seen(ctx, args):
    p = _project(ctx)
    out = store.set_last_seen(ctx.conn, p)
    return out, "inbox seen up to event %d" % out["last_event_id"]


def register(sub):
    p = cli.add_command(sub, "inbox", cmd_list,
                        "what happened that matters to you (the board's "
                        "Inbox)")
    p.add_argument("--unread", action="store_true",
                   help="only unread items")
    p.add_argument("--snoozed", action="store_true",
                   help="only the snoozed items")
    p.add_argument("--tasks", action="store_true",
                   help="list the merged tasks under each sprint's roll-up")
    p.add_argument("--limit", type=int, default=inbox_feed.DEFAULT_LIMIT,
                   help="at most N items, N >= 1 (default %(default)s)")
    isub = p.add_subparsers(dest="inbox_cmd", metavar="COMMAND")
    rd = cli.add_command(isub, "read", cmd_read, "mark an item (or all) "
                         "read")
    rd.add_argument("key", nargs="?", help="the item's key (pm inbox shows "
                    "it)")
    rd.add_argument("--all", action="store_true",
                    help="every item that isn't snoozed or waiting on you")
    rd.add_argument("--unread", action="store_true",
                    help="mark unread instead")
    sn = cli.add_command(isub, "snooze", cmd_snooze, "hide an item until a "
                         "time or until it changes")
    sn.add_argument("key")
    sn.add_argument("--until", metavar="TIME",
                    help="a UTC time (2026-11-27T09:00:00Z) or 1h, 30m, 2d")
    sn.add_argument("--until-change", action="store_true",
                    help="until its task gets a new event")
    sn.add_argument("--clear", action="store_true", help="un-snooze")
    cli.add_command(isub, "seen", cmd_seen, "mark the inbox seen up to "
                    "now (items stay unread)")
