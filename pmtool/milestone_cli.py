"""``pm milestone``: goals delivered over several sprints (storage and
progress rules: :mod:`pmtool.milestones`).

::

    pm milestone add NAME [--goal G] [--target YYYY-MM-DD]
    pm milestone list [--open]
    pm milestone show NAME
    pm milestone update NAME [--name NEW] [--goal G] [--target DATE|-]
    pm milestone close NAME [--force]
    pm milestone reopen NAME
    pm milestone remove NAME
    pm milestone move NAME (--before OTHER | --after OTHER | --top | --bottom)
    pm sprint add NAME --milestone M
    pm sprint set NAME --milestone M|-

It also extends existing commands by wrapping their handlers, so
``cli.py`` needs no edit: ``pm sprint add`` takes ``--milestone``;
``pm sprint list`` groups the sprints by milestone (JSON: each sprint gets
``milestone``, its milestone's name or null, and the payload gets
``milestones``, their progress); ``pm sprint show`` names the sprint's
milestone; ``pm status`` gives the milestone of the sprint in scope (else
the active one) and its progress in one line, and as ``milestone`` in JSON
(null when there is none).

JSON: a milestone is ``{id, project, name, goal, target, status, position,
created, updated, closed}``; with progress (``list``, ``show``, ``pm
status``) it adds ``sprints``, ``sprint_counts``, ``tasks``, ``ratio``,
``days_left`` and ``overdue`` (see :func:`pmtool.milestones.progress`).
Standard library only.
"""

import shlex

from pmtool import cli, milestones as ms, ref_fence
# text_mask: imported by the writes (pm status runs from this module).

N = ref_fence.name  # an agent reads names others wrote quoted


def _summary(p):
    """:func:`milestones.summary` with the name for the reader."""
    return ms.summary(dict(p, name=N(p["name"])))


def _target(value):
    """``--target``: "-" or "" clears it."""
    if value is None:
        return ms._UNSET
    return None if value.strip() in ("", "-") else value


def _fmt_progress_lines(p):
    lines = [_summary(p)]
    if p.get("goal"):
        lines.append("  goal: " + ref_fence.quote(p["goal"], 300))
    if p["status"] == "closed" and p.get("closed"):
        lines.append("  closed: " + p["closed"])
    for s in p["sprints"]:
        lines.append("  %s (%s): %d of %d done" % (N(s["name"]), s["status"],
                                                    s["done"], s["total"]))
    if not p["sprints"]:
        lines.append("  no sprints yet (pm sprint add NAME --milestone %s)"
                     % shlex.quote(p["name"]))
    if p["tasks"]["duplicates"]:
        lines.append("  closed as duplicates (not counted): %d"
                     % p["tasks"]["duplicates"])
    return lines


# ---------------------------------------------------------------- milestone

def cmd_add(ctx, args):
    ctx.ensure_project()
    from pmtool import text_mask
    writer = text_mask.cli_writer()
    m = ms.add_milestone(ctx.conn, ctx.project, args.name, goal=args.goal,
                         target=args.target, writer=writer)
    text_mask.cli_warn(writer, args.name, args.goal)
    text = "added milestone %s" % N(m["name"])
    if m["target"]:
        text += " (target %s)" % m["target"]
    return m, text


def cmd_list(ctx, args):
    ctx.require_project()
    rows = ms.progress(ctx.conn, ctx.project)
    if args.open:
        rows = [p for p in rows if p["status"] == "open"]
    return ({"project": ctx.project, "milestones": rows},
            "\n".join(_summary(p) for p in rows) or "no milestones")


def cmd_show(ctx, args):
    ctx.require_project()
    p = ms.progress(ctx.conn, ctx.project, args.name)
    return p, "\n".join(_fmt_progress_lines(p))


def cmd_update(ctx, args):
    ctx.require_project()
    target = _target(args.target)
    if args.new_name is None and args.goal is None and target is ms._UNSET:
        raise ValueError("nothing to change: pass --name, --goal or "
                         "--target")
    from pmtool import text_mask
    writer = text_mask.cli_writer()
    m = ms.update_milestone(ctx.conn, ctx.project, args.name,
                            new_name=args.new_name, goal=args.goal,
                            target=target, writer=writer)
    text_mask.cli_warn(writer, args.new_name, args.goal)
    if not m["changed"]:
        return m, "milestone %s: nothing changed" % N(m["name"])
    return m, "updated milestone %s: %s" % (N(m["name"]),
                                            ", ".join(m["changed"]))


def cmd_close(ctx, args):
    ctx.require_project()
    m = ms.close_milestone(ctx.conn, ctx.project, args.name, force=args.force)
    p = ms.progress(ctx.conn, ctx.project, m["name"])
    return p, "closed milestone " + _summary(p)


def cmd_reopen(ctx, args):
    ctx.require_project()
    m = ms.reopen_milestone(ctx.conn, ctx.project, args.name)
    return m, "reopened milestone %s" % N(m["name"])


def cmd_remove(ctx, args):
    ctx.require_project()
    m = ms.remove_milestone(ctx.conn, ctx.project, args.name)
    text = "removed milestone %s" % N(m["name"])
    if m["sprints"]:
        text += "; %s now in no milestone" % ", ".join(
            N(x) for x in m["sprints"])
    return m, text


def cmd_move(ctx, args):
    ctx.require_project()
    m = ms.move_milestone(ctx.conn, ctx.project, args.name,
                          before=args.before, after=args.after,
                          top=args.top, bottom=args.bottom)
    rows = ms.list_milestones(ctx.conn, ctx.project)
    data = dict(m, milestones=[r["name"] for r in rows])
    if not m["moved"]:
        return data, "milestone %s: already there" % N(m["name"])
    where = ("to the top" if args.top else "to the bottom" if args.bottom
             else "before %s" % N(args.before) if args.before
             else "after %s" % N(args.after))
    return data, "moved milestone %s %s; order: %s" % (
        N(m["name"]), where, ", ".join(N(r["name"]) for r in rows))


# ---------------------------------------------------------------- sprint

def cmd_sprint_set(ctx, args):
    ctx.require_project()
    if args.milestone is None:
        raise ValueError("nothing to change: pass --milestone NAME (or - "
                         "for none)")
    want = None if args.milestone.strip() in ("", "-") else args.milestone
    s = ms.set_sprint_milestone(ctx.conn, ctx.project, args.name, want)
    out = _with_name(ctx, s)
    if out["milestone"]:
        return out, "%s is in milestone %s" % (N(s["name"]),
                                                N(out["milestone"]))
    return out, "%s is in no milestone" % N(s["name"])


def _names(ctx):
    return {m["id"]: m["name"]
            for m in ms.list_milestones(ctx.conn, ctx.project)}


def _with_name(ctx, s, names=None):
    names = _names(ctx) if names is None else names
    d = dict(s)
    d["milestone"] = names.get(s.get("milestone_id"))
    return d


def _add_with_milestone(add):
    def cmd_sprint_add(ctx, args):
        want = getattr(args, "milestone", None)
        if want is not None and want.strip() not in ("", "-"):
            m = ms.require(ctx.conn, ctx.project, want)  # before adding
            if m["status"] == "closed":
                raise ValueError("milestone %r is closed; reopen it first "
                                 "(pm milestone reopen)" % m["name"])
            s, text = add(ctx, args)
            s = ms.set_sprint_milestone(ctx.conn, ctx.project, s["name"],
                                        m["name"])
            return _with_name(ctx, s), text + " in milestone " + N(m["name"])
        s, text = add(ctx, args)
        return _with_name(ctx, s), text
    return cmd_sprint_add


def _list_by_milestone(lst):
    def cmd_sprint_list(ctx, args):
        data, text = lst(ctx, args)
        progress = ms.progress(ctx.conn, ctx.project)
        names = {p["id"]: p["name"] for p in progress}
        data["sprints"] = [_with_name(ctx, s, names) for s in data["sprints"]]
        data["milestones"] = progress
        if not progress:
            return data, text
        lines = text.split("\n")
        rows = data["sprints"]
        line_of = dict(zip([s["name"] for s in rows], lines[:len(rows)]))
        rest = lines[len(rows):]
        out = []
        for p in progress:
            out.append("Milestone " + _summary(p))
            out += ["  " + line_of[s["name"]] for s in rows
                    if s["milestone"] == p["name"]]
        loose = [s for s in rows if s["milestone"] is None]
        if loose:
            out.append("No milestone:")
            out += ["  " + line_of[s["name"]] for s in loose]
        return data, "\n".join(out + rest)
    return cmd_sprint_list


def _show_with_milestone(show):
    def cmd_sprint_show(ctx, args):
        out, text = show(ctx, args)
        p = ms.progress_of_sprint(ctx.conn, ctx.project, out["name"])
        out["milestone"] = p["name"] if p else None
        if p:
            lines = text.split("\n")
            lines[1:1] = ["  milestone: " + _summary(p)]
            text = "\n".join(lines)
        return out, text
    return cmd_sprint_show


def _status_with_milestone(status):
    def cmd_status(ctx, args):
        data, text = status(ctx, args)
        if "active_sprint" not in data:  # --all, --squads
            return data, text
        sp = data.get("sprint") or data.get("active_sprint")
        p = (ms.progress_of_sprint(ctx.conn, ctx.project, sp["name"])
             if sp and data.get("exists") else None)
        data["milestone"] = p
        if p:
            lines = text.split("\n")  # after the sprint's head line
            lines[1:1] = ["Milestone " + _summary(p)]  # name quoted
            text = ref_fence.framed("\n".join(lines))
        return data, text
    return cmd_status


def _wrap(sub, name, wrapper):
    p = sub.choices.get(name)
    if p is not None and p.get_default("func") is not None:
        p.set_defaults(func=wrapper(p.get_default("func")))
    return p


def register(subparsers):
    p = cli.add_command(subparsers, "milestone", None,
                        "group sprints under a goal and track its progress")
    sub = p.add_subparsers(dest="milestone_cmd", metavar="COMMAND",
                           required=True)
    a = cli.add_command(sub, "add", cmd_add, "add an open milestone")
    a.add_argument("name")
    a.add_argument("--goal", default="")
    a.add_argument("--target", metavar="YYYY-MM-DD",
                   help="the date it should be done by")
    ls = cli.add_command(sub, "list", cmd_list,
                         "milestones with their progress, open first")
    ls.add_argument("--open", action="store_true",
                    help="only open milestones")
    sh = cli.add_command(sub, "show", cmd_show,
                         "a milestone's goal, target, sprints and progress")
    sh.add_argument("name")
    u = cli.add_command(sub, "update", cmd_update,
                        "rename a milestone or change its goal or target")
    u.add_argument("name")
    u.add_argument("--name", dest="new_name", metavar="NEW")
    u.add_argument("--goal")
    u.add_argument("--target", metavar="YYYY-MM-DD|-",
                   help='the new target date; "-" clears it')
    c = cli.add_command(sub, "close", cmd_close,
                        "close a milestone (refused while it has open "
                        "sprints)")
    c.add_argument("name")
    c.add_argument("--force", action="store_true",
                   help="close it even with sprints still open")
    r = cli.add_command(sub, "reopen", cmd_reopen, "reopen a closed milestone")
    r.add_argument("name")
    rm = cli.add_command(sub, "remove", cmd_remove,
                         "delete a milestone; its sprints stay, in no "
                         "milestone")
    rm.add_argument("name")
    mv = cli.add_command(sub, "move", cmd_move,
                         "change a milestone's place in the list (open "
                         "milestones stay first)")
    mv.add_argument("name")
    where = mv.add_mutually_exclusive_group(required=True)
    where.add_argument("--before", metavar="OTHER",
                       help="place it just before milestone OTHER")
    where.add_argument("--after", metavar="OTHER",
                       help="place it just after milestone OTHER")
    where.add_argument("--top", action="store_true",
                       help="place it first")
    where.add_argument("--bottom", action="store_true",
                       help="place it last")

    ssub = cli.subcommands(subparsers, "sprint")
    st = cli.add_command(ssub, "set", cmd_sprint_set,
                         "put a sprint in a milestone (or in none)")
    st.add_argument("name")
    st.add_argument("--milestone", metavar="NAME|-",
                    help='the milestone; "-" for none')
    add = _wrap(ssub, "add", _add_with_milestone)
    if add is not None:
        add.add_argument("--milestone", metavar="NAME",
                         help="the milestone the sprint belongs to")
    _wrap(ssub, "list", _list_by_milestone)
    _wrap(ssub, "show", _show_with_milestone)
    _wrap(subparsers, "status", _status_with_milestone)
