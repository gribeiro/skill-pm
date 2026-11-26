"""``pm stats [--sprint NAME|all]``: cycle time, runs, rework, success.

See :mod:`pmtool.stats`. Read-only.
"""

from pmtool import cli, stats


def cmd_stats(ctx, args):
    data = stats.stats(ctx.conn, ctx.project, cli._sprint_selector(args))
    return data, stats.fmt_text(data)


def register(subparsers):
    p = cli.add_command(subparsers, "stats", cmd_stats,
                        "cycle time, runs, rework and success per sprint")
    p.add_argument("--sprint", metavar="NAME|all",
                   help='sprint to report on (default: the active sprint, '
                        'else all; "all" for every sprint)')
