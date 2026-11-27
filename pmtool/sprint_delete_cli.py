"""``pm sprint delete NAME [--force]``: delete an empty planned sprint
(:mod:`pmtool.sprint_delete`).

Refused unless the sprint is planned with no tasks and no updates; refused
when a goal request's plan names it unless ``--force`` (the plan keeps the
name and shows the sprint as deleted). ``--json``: ``{sprint, goal,
plans}``.
"""

from pmtool import cli, sprint_delete


def cmd_delete(ctx, args):
    ctx.require_project()
    out = sprint_delete.delete_sprint(ctx.conn, ctx.project, args.name,
                                      force=args.force)
    text = "deleted sprint %s" % out["sprint"]
    if out["plans"]:
        text += " (the plan of request%s %s now shows it as deleted)" % (
            "" if len(out["plans"]) == 1 else "s",
            ", ".join("#%d" % r for r in out["plans"]))
    return out, text


def register(subparsers):
    ssub = cli.subcommands(subparsers, "sprint")
    d = cli.add_command(ssub, "delete", cmd_delete,
                        "delete an empty planned sprint")
    d.add_argument("name")
    d.add_argument("--force", action="store_true",
                   help="delete it even when a request's plan names it")
