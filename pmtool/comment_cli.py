"""``pm comment`` (and ``pm task comment``): a task's comment thread.

Comments are stored by :mod:`pmtool.comments`. The CLI is what the PM and
workers use, so ``add`` defaults to author ``pm`` (``--author worker|you``
for the others); the board always posts as ``you``. Text comes from the
argument, or from stdin when it is ``-`` or left out.

``pm comment list`` without a slug lists the whole project, which is how the
PM reads what the user wrote since its last look::

    pm comment list --author you --since 1234 --json   # 1234: an event id

``--since`` takes an event id (comments added by a later event; the
output's ``latest_event_id`` is the value to pass next time) or a UTC time
(``2026-11-26T10:00:00Z``: comments created after it).

This module also adds ``pm task comment SLUG TEXT`` (the same as ``pm
comment add``) and puts the task's ``comments`` (oldest first) into ``pm
task show``, by wrapping that command's handler, so ``cli.py`` needs no
edit. Standard library only.
"""

import re
import sys

from pmtool import cli, comments, db, ref_fence  # text_mask: where it is used

_TIME_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


def _text(value):
    if value is None or value == "-":
        if sys.stdin is None or sys.stdin.isatty():
            raise ValueError("pass the comment text, or pipe it on stdin")
        return sys.stdin.read()
    return value


def _id(text):
    try:
        n = int(str(text).lstrip("#"))
    except ValueError:
        raise ValueError("invalid comment id %r" % (text,)) from None
    if n < 1:
        raise ValueError("invalid comment id %r" % (text,))
    return n


def _since(text):
    """(event id, None) or (None, time) from ``--since``."""
    if text is None:
        return None, None
    s = str(text).strip()
    if s.isdigit():
        return int(s), None
    if _TIME_RE.match(s):
        return None, s
    raise ValueError("--since takes an event id or a UTC time like "
                     "2026-11-26T10:00:00Z, got %r" % (text,))


def fmt_comment(c, slug=False):
    head = "#%d  %s  %s%s" % (c["id"], c["created"], c["author"],
                              " (edited)" if c.get("edited") else "")
    if slug:
        head += "  on " + c["slug"]
    return head + "\n    " + c["body"].replace("\n", "\n    ")


def cmd_add(ctx, args):
    from pmtool import text_mask
    ctx.require_project()
    body = _text(args.text)
    writer = text_mask.cli_writer(args.author)
    c = comments.add_comment(ctx.conn, ctx.project, cli._slug(args.slug),
                             body, author=args.author, writer=writer)
    text_mask.cli_warn(writer, body)
    return c, "commented on %s (#%d, as %s)" % (c["slug"], c["id"],
                                                c["author"])


def cmd_list(ctx, args):
    ctx.require_project()
    since_event, since_time = _since(args.since)
    latest = db.latest_event_id(ctx.conn, ctx.project)
    if args.slug and (args.author or args.since):
        raise ValueError("--author and --since list the whole project; "
                         "leave out SLUG")
    if args.slug:
        rows = comments.list_comments(ctx.conn, ctx.project,
                                      cli._slug(args.slug))
        data = {"project": ctx.project, "slug": cli._slug(args.slug),
                "comments": rows, "latest_event_id": latest}
    else:
        rows = comments.project_comments(
            ctx.conn, ctx.project, author=args.author,
            since_event=since_event, since_time=since_time)
        data = {"project": ctx.project, "author": args.author,
                "since": args.since, "comments": rows,
                "latest_event_id": latest}
    text = "\n".join(fmt_comment(c, slug=not args.slug)
                     for c in rows) or "no comments"
    if rows:  # an agent reads the comments inside one fence
        text = ref_fence.block("%d comment(s), oldest first" % len(rows),
                               text, "what the user, the PM and workers "
                               "wrote on the task")
    return data, text


def cmd_edit(ctx, args):
    from pmtool import text_mask
    ctx.require_project()
    body = _text(args.text)
    old = comments.get_comment(ctx.conn, ctx.project, _id(args.id))
    writer = text_mask.cli_writer(old["author"])
    c = comments.edit_comment(ctx.conn, ctx.project, old["id"], body,
                              writer=writer)
    text_mask.cli_warn(writer, body)
    return c, "edited comment #%d on %s" % (c["id"], c["slug"])


def cmd_delete(ctx, args):
    ctx.require_project()
    c = comments.delete_comment(ctx.conn, ctx.project, _id(args.id))
    return ({"deleted": True, "comment": c},
            "deleted comment #%d on %s" % (c["id"], c["slug"]))


def _add_args(p):
    p.add_argument("slug")
    p.add_argument("text", nargs="?",
                   help="the comment ('-' or left out: read stdin)")
    p.add_argument("--author", choices=comments.AUTHORS, default="pm",
                   help="who wrote it (default pm)")


def _show_with_comments(show):
    def cmd_task_show(ctx, args):
        out, text = show(ctx, args)
        rows = comments.list_comments(ctx.conn, ctx.project, out["slug"])
        out["comments"] = rows
        if rows:
            body = "\n".join("    " + fmt_comment(c).replace("\n", "\n    ")
                             for c in rows)
            text += "\n  comments:\n" + ref_fence.block(
                "  %d comment(s), oldest first" % len(rows), body,
                "what the user, the PM and workers wrote on the task")
        return out, text
    return cmd_task_show


def _task_commands(sub):
    """The ``pm task`` subcommand group, or None."""
    if "task" not in sub.choices:
        return None
    try:
        return cli.subcommands(sub, "task")
    except KeyError:
        return None


def register(sub):
    p = cli.add_command(sub, "comment", None, "a task's comment thread")
    csub = p.add_subparsers(dest="comment_cmd", metavar="COMMAND",
                            required=True)
    _add_args(cli.add_command(csub, "add", cmd_add, "comment on a task"))
    ls = cli.add_command(csub, "list", cmd_list,
                         "a task's comments, or the project's")
    ls.add_argument("slug", nargs="?",
                    help="one task (default: every task of the project)")
    ls.add_argument("--author", choices=comments.AUTHORS,
                    help="only this author's comments")
    ls.add_argument("--since", metavar="EVENT_ID|TIME",
                    help="only comments added after this event id or time")
    ed = cli.add_command(csub, "edit", cmd_edit, "replace a comment's text")
    ed.add_argument("id")
    ed.add_argument("text", nargs="?",
                    help="the new text ('-' or left out: read stdin)")
    dl = cli.add_command(csub, "delete", cmd_delete, "delete a comment")
    dl.add_argument("id")

    tsub = _task_commands(sub)
    if tsub is not None:
        _add_args(cli.add_command(tsub, "comment", cmd_add,
                                  "comment on a task (= pm comment add)"))
        show = tsub.choices.get("show")
        if show is not None and show.get_default("func") is not None:
            show.set_defaults(func=_show_with_comments(
                show.get_default("func")))
