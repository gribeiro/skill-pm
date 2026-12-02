"""``pm sprint rename OLD NEW [--dry-run]``: rename a sprint of any status
(:mod:`pmtool.sprint_rename`).

``OLD`` is the name as stored, its one-line form when only one sprint has
it, or ``'#N'``, its number in ``pm sprint list`` (quote it: an unquoted
``#`` starts a shell comment). ``NEW`` goes through ``pm sprint add``'s
checks. ``--dry-run`` lists what would change and changes nothing.
``--json``: ``{project, from, to, status, number, counts, dry_run}``.

Not a PM-only command: like ``pm sprint add``, ``delete``, ``set`` and
``update`` (``pmtool.pm_gate``), and the board's rename is the user's.
"""

from pmtool import cli, sprint_rename, sprint_text


def cmd_rename(ctx, args):
    ctx.require_project()
    if args.dry_run:
        out = sprint_rename.plan(ctx.conn, ctx.project, args.old, args.new)
        head = "would rename sprint %s to %s (dry run: nothing changed)"
    else:
        # The user at a terminal renames as "you", as on the board.
        from pmtool import needs_pm
        by = "you" if needs_pm.for_pm(ctx.conn, ctx.project) == "user" \
            else "pm"
        out = sprint_rename.rename(ctx.conn, ctx.project, args.old,
                                   args.new, by=by)
        head = "renamed sprint %s to %s"
    text = head % (sprint_text.named(out["from"]),
                   sprint_text.named(out["to"]))
    text += "\n  %s" % sprint_rename.counts_text(out["counts"])
    return out, text


def register(subparsers):
    ssub = cli.subcommands(subparsers, "sprint")
    r = cli.add_command(ssub, "rename", cmd_rename,
                        "rename a sprint (any status); everything that "
                        "names it follows")
    r.add_argument("old", metavar="OLD",
                   help="the name, or '#N': its number in pm sprint list")
    r.add_argument("new", metavar="NEW")
    r.add_argument("--dry-run", action="store_true",
                   help="list what would change, change nothing")
