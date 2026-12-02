"""``pm sprint delete NAME [--force]``: delete an empty planned sprint
(:mod:`pmtool.sprint_delete`).

Refused unless the sprint is planned with no tasks and no updates; refused
when a goal request's plan names it unless ``--force`` (the plan keeps the
name and shows the sprint as deleted). A roadmap goal planned into it goes
back to approved. ``--json``: ``{sprint, goal, plans, views, snoozes,
roadmap}``: the saved views that pick it (left as they are), the triage
items snoozed until it starts (moved to the next planned sprint, or woken
when none is left) and the ids of the roadmap goals put back to approved.
"""

from pmtool import cli, ref_fence, sprint_delete, sprint_text


def cmd_delete(ctx, args):
    ctx.require_project()
    # The user at a terminal deletes as "you", as on the board, so a
    # roadmap goal put back to approved waits on the PM again.
    from pmtool import needs_pm
    by = "you" if needs_pm.for_pm(ctx.conn, ctx.project) == "user" else "pm"
    out = sprint_delete.delete_sprint(ctx.conn, ctx.project, args.name,
                                      force=args.force, by=by)
    text = "deleted sprint %s" % sprint_text.named(out["sprint"],
                                                    quoted=False)
    if out["plans"]:
        text += " (the plan of request%s %s now shows it as deleted)" % (
            "" if len(out["plans"]) == 1 else "s",
            ", ".join("#%d" % r for r in out["plans"]))
    if out.get("roadmap"):
        text += "\nroadmap goal%s %s %s back to approved (planned into " \
                "it; the PM plans %s again)" % (
                    "" if len(out["roadmap"]) == 1 else "s",
                    ", ".join("#%d" % i for i in out["roadmap"]),
                    "is" if len(out["roadmap"]) == 1 else "are",
                    "it" if len(out["roadmap"]) == 1 else "them")
    if out["views"]:
        text += "\nsaved view%s %s still pick%s it (left as %s; the board shows " \
                "the sprint as deleted)" % (
                    "" if len(out["views"]) == 1 else "s",
                    ", ".join(ref_fence.named(v["name"])
                              for v in out["views"]),
                    "s" if len(out["views"]) == 1 else "",
                    "it is" if len(out["views"]) == 1 else "they are")
    sn = out["snoozes"]
    if sn["moved"]:
        text += "\ntriage %s snoozed until it starts: now until %s starts" % (
            ", ".join("#%d" % i for i in sn["moved"]),
            ref_fence.name(sn["until"]))
    if sn["woke"]:
        text += "\ntriage %s snoozed until it starts: back in triage (no " \
                "planned sprint left)" % ", ".join("#%d" % i for i in sn["woke"])
    return out, text


def register(subparsers):
    ssub = cli.subcommands(subparsers, "sprint")
    d = cli.add_command(ssub, "delete", cmd_delete,
                        "delete an empty planned sprint")
    d.add_argument("name")
    d.add_argument("--force", action="store_true",
                   help="delete it even when a request's plan names it")
