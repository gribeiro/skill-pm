"""``pm run start|finish|list``: record worker runs on a task.

See :mod:`pmtool.runs` for how runs are stored.
"""

from pmtool import cli, runs


def fmt_run(r):
    if r["finished"] is None:
        state = "open"
    else:
        state = "%s in %ss" % (r["outcome"], r["seconds"])
    bits = ["#%d" % r["run"], r["started"], state]
    if r.get("model"):
        bits.append("model: " + r["model"])
    if r.get("verdict"):
        bits.append("verdict: " + r["verdict"])
    return "  ".join(bits)


def fmt_summary(s):
    return ("runs: %d  rework: %d  open: %s  total: %ss"
            % (s["runs"], s["rework"], "yes" if s["open"] else "no",
               s["total_seconds"]))


def cmd_run_start(ctx, args):
    t = cli._get_task(ctx, args.slug)
    from pmtool.plugins import boot
    boot.before_run_start(ctx, t, args)  # PMError on a plugin veto
    out = runs.start_run(ctx.conn, ctx.project, t["slug"], model=args.model,
                         note=args.note, force=args.force)
    text = "started run #%d on %s" % (out["run"], t["slug"])
    if out["abandoned"]:
        text = ("abandoned run #%d; " % out["abandoned"]["run"]) + text
    return dict(out, slug=t["slug"]), text


def cmd_run_finish(ctx, args):
    t = cli._get_task(ctx, args.slug)
    out = runs.finish_run(ctx.conn, ctx.project, t["slug"], args.outcome,
                          verdict=args.verdict)
    return (dict(out, slug=t["slug"]),
            "finished run #%d on %s: %s in %ss"
            % (out["run"], t["slug"], out["outcome"], out["seconds"]))


def cmd_run_list(ctx, args):
    t = cli._get_task(ctx, args.slug)
    rs = runs.list_runs(ctx.conn, ctx.project, t["slug"])
    s = runs.summary(ctx.conn, ctx.project, t["slug"])
    text = "\n".join([fmt_summary(s)] + [fmt_run(r) for r in rs])
    return {"slug": t["slug"], "runs": rs, "run_summary": s}, text


def register(subparsers):
    p = cli.add_command(subparsers, "run", None, "record worker runs")
    rsub = p.add_subparsers(dest="run_cmd", metavar="COMMAND", required=True)

    s = cli.add_command(rsub, "start", cmd_run_start,
                        "record that a worker started on a task")
    s.add_argument("slug")
    s.add_argument("--model", help="worker model")
    s.add_argument("--note", help="free text, e.g. what the run is for")
    s.add_argument("--force", action="store_true",
                   help="abandon an unfinished run first")

    f = cli.add_command(rsub, "finish", cmd_run_finish,
                        "record the reviewed outcome of the open run")
    f.add_argument("slug")
    f.add_argument("--outcome", required=True, choices=runs.OUTCOMES)
    f.add_argument("--verdict", help="review verdict, one line")

    l = cli.add_command(rsub, "list", cmd_run_list, "list a task's runs")
    l.add_argument("slug")
