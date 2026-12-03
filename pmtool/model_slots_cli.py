"""``pm project slots [MODEL N|-]``: worker slots per model
(:mod:`pmtool.model_slots`; docs/spikes/mixed-model-routing.md, 6.1).

``pm project slots`` lists the pools; ``pm project slots gpt-6.2-sol 4``
gives the model 4 slots of its own (its runs no longer count against
``max_workers``); ``pm project slots gpt-6.2-sol -`` puts it back in the
shared pool. Setting is the user's or the PM's (:mod:`pmtool.pm_gate`:
workers, leads and sub-agents are refused); listing is for anyone.
"""

from pmtool import cli, model_slots


def cmd_slots(ctx, args):
    ctx.require_project()
    project = ctx.project
    changed = None
    if args.model is not None:
        if args.count is None:
            raise ValueError("give the model's slots too: pm project slots "
                             "%s N (0 to %d), or - to share max_workers "
                             "again" % (args.model, model_slots.MAX))
        count = None if args.count.strip() == "-" else \
            model_slots.check_count(args.count)
        changed = model_slots.set_count(ctx.conn, project, args.model, count)
    data = model_slots.payload(ctx.conn, project)
    text = model_slots.text(data["pools"])
    if changed is not None:
        data["changed"] = changed
        if changed["slots"] is None:
            head = "%s: shares max_workers (%s) again" % (
                changed["model"], data["max_workers"])
        else:
            head = "%s: %d worker slot%s of its own" % (
                changed["model"], changed["slots"],
                "" if changed["slots"] == 1 else "s")
        if not changed["changed"]:
            head += " (unchanged)"
        text = head + "\n" + text
    return data, text


def register(subparsers):
    proj = cli.subcommands(subparsers, "project")
    p = cli.add_command(proj, "slots", cmd_slots,
                        "worker slots per model: list the pools, or give a "
                        "model slots of its own (- shares max_workers "
                        "again)")
    p.add_argument("model", nargs="?", metavar="MODEL",
                   help="a registered model (pm model list)")
    p.add_argument("count", nargs="?", metavar="N|-",
                   help="its own slots, 0 to %d; - to share max_workers "
                        "again" % model_slots.MAX)
