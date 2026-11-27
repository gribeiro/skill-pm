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

from pmtool import cli, inbox as store, inbox_feed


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
    mark = "*" if i["unread"] else " "
    title = i["title"]
    if i.get("new_count"):
        title += " (%d new)" % i["new_count"]
    head = "%s %s  %s%s" % (mark, i["time"], title, _snoozed(i))
    out = "%s\n    %s\n    key: %s" % (head, i["summary"], i["key"])
    for m in (i.get("members") or ()) if members else ():
        out += "\n      %s %s%s" % (m["task"], m["title"],
                                     "  (warnings)" if m["warnings"] else "")
    return out


def cmd_list(ctx, args):
    p = _project(ctx)
    data = inbox_feed.inbox(ctx.conn, p, unread=args.unread,
                            limit=args.limit, snoozed=args.snoozed)
    lines = ["%d waiting on you, %d unread%s" % (
        data["waiting"], data["unread"],
        ", %d snoozed" % data["snoozed"] if data["snoozed"] else "")]
    if not args.snoozed and not any(s["id"] == inbox_feed.WAITING
                                    for s in data["sections"]):
        lines += ["", "Nothing is waiting on you."]
    for sec in data["sections"]:
        lines += ["", "%s (%d):" % (sec["title"], sec["count"])]
        lines += [fmt_item(i, args.tasks) for i in sec["items"]]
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
                   help="at most N items (default %(default)s)")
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
