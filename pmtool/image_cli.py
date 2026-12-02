"""``pm image list`` and ``pm image prune``: the project's images on
Needs-you questions and answers (:mod:`pmtool.images`;
docs/spikes/needs-you-images.md, section 2.5).

A project holds at most 512 MB of images (attached and drafts). ``list``
shows them, newest first, with where each is and its path. ``prune
--older-than DAYS`` deletes the files of attached images created more
than DAYS days ago and marks their rows ``removed`` (the row stays, so a
delivery can say what was there); without ``--apply`` it only lists them.
Drafts are the sweep's (``pm gc --apply``). Pruning is the user's only:
an agent is refused."""

from pmtool import cli, images


def _line(d):
    state = (" (missing: no longer on this computer)" if d["missing"]
             else "")
    return "%s  %-28s %-5s %4d x %-5d %9s  %s\n    %s%s" % (
        d["id"][:8], d["where"], images.LABEL[d["type"]], d["width"],
        d["height"], images.fmt_size(d["bytes"]), d["created"], d["path"],
        state)


def cmd_list(ctx, args):
    ctx.require_project()
    rows = images.list_images(ctx.conn, ctx.project)
    used = images.project_bytes(ctx.conn, ctx.project)
    data = {"project": ctx.project, "images": rows, "bytes": used,
            "limit": images.PROJECT_MAX_BYTES}
    head = "%d image%s, %s of 512 MB" % (len(rows), "" if len(rows) == 1
                                         else "s", images.fmt_size(used))
    return data, "\n".join([head] + [_line(d) for d in rows])


def cmd_prune(ctx, args):
    from pmtool import plugin_trust
    if plugin_trust.agent_problem():
        raise cli.PMError(images.PRUNE_AGENT)
    ctx.require_project()
    out = images.prune(ctx.conn, ctx.project, args.older_than,
                       apply=args.apply)
    n = out["count"]
    what = "%d image%s (%s) created more than %d day%s ago" % (
        n, "" if n == 1 else "s", images.fmt_size(out["bytes"]),
        args.older_than, "" if args.older_than == 1 else "s")
    if not n:
        text = "no attached images created more than %d day%s ago" % (
            args.older_than, "" if args.older_than == 1 else "s")
    elif args.apply:
        text = "removed the files of " + what
    else:
        text = "\n".join(["%s would be removed (pass --apply):" % what] +
                         ["  %s  %s  %s" % (d["id"][:8], d["where"],
                                            d["path"])
                          for d in out["images"]])
    return out, text


def register(sub):
    p = cli.add_command(sub, "image", None,
                        "images on Needs-you questions and answers")
    isub = p.add_subparsers(dest="image_cmd", metavar="COMMAND",
                            required=True)
    cli.add_command(isub, "list", cmd_list,
                    "the project's images, newest first, with their paths")
    pr = cli.add_command(isub, "prune", cmd_prune,
                         "delete the files of attached images older than "
                         "DAYS days (the user only)")
    pr.add_argument("--older-than", type=int, required=True, metavar="DAYS",
                    help="images created more than DAYS days ago")
    pr.add_argument("--apply", action="store_true",
                    help="really delete them (without it: list them)")
