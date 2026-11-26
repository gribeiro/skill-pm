"""``pm stats [--sprint NAME|all] [--burnup]``: cycle time, runs, rework,
success; ``--burnup`` prints a sprint's burn-up series instead.

See :mod:`pmtool.stats` and :mod:`pmtool.burnup`. Read-only.
"""

from pmtool import burnup, cli, stats


def cmd_stats(ctx, args):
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
