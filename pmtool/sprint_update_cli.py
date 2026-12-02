"""``pm sprint update`` and ``pm sprint updates``: short written status
updates on a sprint, each with a health flag, kept as history (storage:
:mod:`pmtool.sprint_updates`, table ``sprint_updates``).

::

    pm sprint update [NAME] --health on-track|at-risk|off-track --text T
    pm sprint updates [NAME] [--json]

``NAME`` defaults to the active sprint; the text comes from ``--text`` or,
when that is ``-`` or left out, from stdin. ``pm sprint show`` gains
``latest_update`` (the newest update or null) and ``pm sprint close`` posts
one from the retro (see :func:`post_close_update`). Both are done by
wrapping those commands' handlers, so ``cli.py`` needs no edit.

JSON: an update is ``{id, project, sprint, health, body, author,
created}`` (``created`` is UTC, ``YYYY-MM-DDTHH:MM:SSZ``); ``pm sprint
updates --json`` prints ``{project, sprint, updates}``, newest first.
Standard library only.
"""

import sys
from datetime import datetime, timezone

from pmtool import cli, ref_fence, sprint_text, sprint_updates, text_mask

HEALTH_LABEL = {"on-track": "On track", "at-risk": "At risk",
                "off-track": "Off track"}
AUTHOR_LABEL = {"pm": "PM", "you": "you", "worker": "worker"}
# `pm sprint close` skips its automatic update when one was posted this
# recently (the PM's own closing update).
RECENT_S = 5 * 60


def _text(value):
    if value is None or value == "-":
        if sys.stdin is None or sys.stdin.isatty():
            raise ValueError("pass --text, or pipe the update on stdin")
        value = sys.stdin.read()
    if not value.strip():
        raise ValueError("the update text is empty")
    return value


def fmt_update(u, indent="  ", user=True):
    """An update as text: a head line, then its body indented (``user``
    False: the body inside a reference-data fence, for an agent)."""
    lines = ["%s#%d %s, by %s, %s" % (indent, u["id"],
                                      HEALTH_LABEL.get(u["health"],
                                                       u["health"]),
                                      AUTHOR_LABEL.get(u["author"],
                                                       u["author"]),
                                      u["created"])]
    body = (u["body"] or "").strip("\n")
    if not user and body:
        return "\n".join(lines + [ref_fence.wrap(
            indent + "  The update's text", body,
            "what the PM or the user wrote")])
    lines += [indent + "  " + line for line in body.splitlines()]
    return "\n".join(lines)


def cmd_update(ctx, args):
    ctx.require_project()
    s = cli._pick_sprint(ctx, args.name)
    body = _text(args.text)
    writer = text_mask.cli_writer(args.author)
    u = sprint_updates.add_sprint_update(ctx.conn, ctx.project, s["name"],
                                         args.health, body,
                                         author=args.author, writer=writer)
    text_mask.cli_warn(writer, body)
    return u, "posted update #%d on %s: %s" % (
        u["id"], sprint_text.named(u["sprint"], quoted=False),
        HEALTH_LABEL[u["health"]])


def cmd_updates(ctx, args):
    ctx.require_project()
    s = cli._pick_sprint(ctx, args.name)
    rows = sprint_updates.list_sprint_updates(ctx.conn, ctx.project,
                                              s["name"])
    text = "\n".join(fmt_update(u) for u in rows)
    name = ref_fence.name(s["name"])
    if rows:  # an agent reads them inside one reference-data fence
        text = ref_fence.block("%s updates (newest first)" % name, text,
                               "what the PM and the user wrote",
                               plain="%s updates (newest first):\n%s"
                               % (name, text))
    return ({"project": ctx.project, "sprint": s["name"], "updates": rows},
            text if rows else "no updates on %s yet" % name)


# ------------------------------------------------------------ at close

def close_health(retro):
    """Health of a closing sprint: off-track when more tasks were carried
    over than done, at-risk when any was carried over or blocked, else
    on-track."""
    done, carried = len(retro.get("done") or ()), len(retro.get("carried")
                                                      or ())
    if carried > done:
        return "off-track"
    if carried or retro.get("blocked"):
        return "at-risk"
    return "on-track"


def close_summary(retro):
    """The retro as one line, e.g. "Sprint closed: 5 done, 2 carried over
    to Sprint 3, 1 blocked, 1 reworked."."""
    parts = ["%d done" % len(retro.get("done") or ())]
    if retro.get("carried"):
        to = retro.get("carried_to")
        parts.append("%d carried over %s" % (
            len(retro["carried"]), ("to " + to) if to else "(unscheduled)"))
    if retro.get("blocked"):
        parts.append("%d blocked" % len(retro["blocked"]))
    if retro.get("rework"):
        parts.append("%d reworked" % len(retro["rework"]))
    return "Sprint closed: " + ", ".join(parts) + "."


def _age_s(created):
    try:
        t = datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None
    return (datetime.now(timezone.utc)
            - t.replace(tzinfo=timezone.utc)).total_seconds()


def post_close_update(conn, project, retro):
    """Post the closing update for ``retro`` (as the PM) unless the sprint
    got one in the last ``RECENT_S`` seconds; the new update, or None."""
    last = sprint_updates.latest_sprint_update(conn, project, retro["sprint"])
    if last is not None:
        age = _age_s(last["created"])
        if age is not None and age < RECENT_S:
            return None
    return sprint_updates.add_sprint_update(
        conn, project, retro["sprint"], close_health(retro),
        close_summary(retro), author="pm")


def _close_with_update(close):
    def cmd_sprint_close(ctx, args):
        retro, text = close(ctx, args)
        u = post_close_update(ctx.conn, ctx.project, retro)
        retro["update"] = u
        text += ("\n  posted update #%d: %s" % (u["id"],
                                               HEALTH_LABEL[u["health"]])
                 if u else "\n  update: kept the one posted in the last "
                 "%d minutes" % (RECENT_S // 60))
        return retro, text
    return cmd_sprint_close


def _show_with_update(show):
    def cmd_sprint_show(ctx, args):
        out, text = show(ctx, args)
        u = sprint_updates.latest_sprint_update(ctx.conn, ctx.project,
                                                out["name"])
        out["latest_update"] = u
        if u:
            lines = text.split("\n")
            lines[2:2] = ["  latest update:", fmt_update(
                u, "    ", user=ref_fence.for_user())]
            text = "\n".join(lines)
        return out, text
    return cmd_sprint_show


def _wrap(ssub, name, wrapper):
    p = ssub.choices.get(name)
    if p is not None and p.get_default("func") is not None:
        p.set_defaults(func=wrapper(p.get_default("func")))


def register(subparsers):
    ssub = cli.subcommands(subparsers, "sprint")
    u = cli.add_command(ssub, "update", cmd_update,
                        "post a status update on a sprint (default: the "
                        "active one) with a health flag")
    u.add_argument("name", nargs="?")
    u.add_argument("--health", required=True,
                   choices=sprint_updates.HEALTHS)
    u.add_argument("--text", metavar="T",
                   help="the update ('-' or left out: read stdin)")
    u.add_argument("--author", choices=("pm", "you"), default="pm",
                   help="who wrote it (default pm)")
    ls = cli.add_command(ssub, "updates", cmd_updates,
                         "a sprint's updates, newest first (default: the "
                         "active sprint)")
    ls.add_argument("name", nargs="?")
    _wrap(ssub, "show", _show_with_update)
    _wrap(ssub, "close", _close_with_update)
