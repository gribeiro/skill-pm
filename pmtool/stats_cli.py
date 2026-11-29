"""``pm stats [--sprint NAME|all] [--burnup] [--by X [--last N]]``: cycle
time, runs, rework, success; ``--burnup`` prints a sprint's burn-up series
instead; ``--by`` splits closed sprints' tasks by label, priority, model,
squad or template (``--json``: :func:`pmtool.insights.insights`).

See :mod:`pmtool.stats`, :mod:`pmtool.burnup` and :mod:`pmtool.insights`.
Read-only.
"""

from pmtool import burnup, cli, insights, stats


def cmd_stats(ctx, args):
    if args.last is not None and not args.by:
        raise ValueError("--last goes with --by")
    if args.by:
        if args.burnup:
            raise ValueError("--by and --burnup don't go together")
        sel = cli._sprint_selector(args)
        if sel is not None and args.last is not None:
            raise ValueError("pass --sprint or --last, not both")
        data = insights.insights(ctx.conn, ctx.project,
                                 sprint=None if sel == "*" else sel,
                                 last=args.last, by=args.by)
        return data, insights.fmt_by(data, args.by)
    if args.burnup:
        data = burnup.burnup(ctx.conn, ctx.project, cli._sprint_selector(args))
        return data, burnup.fmt_text(data)
    data = stats.stats(ctx.conn, ctx.project, cli._sprint_selector(args))
    return data, stats.fmt_text(data)


def register(subparsers):
    p = cli.add_command(subparsers, "stats", cmd_stats,
                        "cycle time, runs, rework and success per sprint")
    p.add_argument("--sprint", metavar="NAME|all",
                   help='sprint to report on (default: the active sprint, '
                        'else all; "all" for every sprint)')
    p.add_argument("--burnup", action="store_true",
                   help="print the sprint's burn-up series (scope, started "
                        "and completed over time) instead")
    p.add_argument("--by", choices=insights.GROUPINGS,
                   help="split the tasks of closed sprints (or --sprint "
                        "NAME) by label, priority, model (of the first "
                        "run), squad or template: median cycle time, "
                        "rework, first-pass rate, run outcomes")
    p.add_argument("--last", type=int, metavar="N",
                   help="with --by: only the last N closed sprints")
