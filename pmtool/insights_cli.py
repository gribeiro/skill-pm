"""``pm insights [--window sprint|N|all] [--all]``: the Insights findings (what
keeps going wrong, where the work gets stuck, what it cost), one plain
sentence each with the tasks behind it and a suggested action; ``--json``
is the payload of ``GET /api/insights/findings``; ``--all`` lifts the cap
of five per question (``?all=1``). See
:mod:`pmtool.findings` and docs/insights.md. Read-only.
"""

from pmtool import cli, findings


def cmd_insights(ctx, args):
    ctx.require_project()
    data = findings.findings(ctx.conn, ctx.project, window=args.window,
                             cap=None if args.all else
                             findings.MAX_PER_QUESTION)
    return data, findings.fmt_text(data)


def register(subparsers):
    p = cli.add_command(subparsers, "insights", cmd_insights,
                        "what keeps going wrong, where the work gets stuck "
                        "and what it cost, as findings to act on")
    p.add_argument("--window", default=findings.DEFAULT_WINDOW,
                   metavar="sprint|N|all",
                   help="the sprints to look at: the current one, the last "
                        "N (default %s) or all" % findings.DEFAULT_WINDOW)
    p.add_argument("--all", action="store_true",
                   help="every finding, not only the first %d per question"
                        " (for the analyst)" % findings.MAX_PER_QUESTION)
    # pm insights runs|show|history|add|say|done|fail: the Insights store
    # (pmtool.insights_store_cmd, docs/insights-store.md).
    from pmtool import insights_store_cmd
    insights_store_cmd.add_to(p)
