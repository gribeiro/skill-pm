"""The Insights analyst run's commands (:mod:`pmtool.insights_run`;
docs/insights-store.md, section 13)::

    pm insights write [--wait SECONDS]    (you or the PM: start the analyst)

and two additions to built-in commands, made by wrapping their handlers
(the handler's name is kept, so pm_gate's rules for them are unchanged):

- ``pm sprint close`` starts a run when ``insights.auto`` is on (default
  on) and says so; a start that fails is a warning line, never a failed
  close;
- ``pm project show`` says whether a sprint close writes insights.

Who may start a run comes from who the caller is
(``insights_store.caller``): the analyst run itself and other agents are
refused (pm_gate refuses the analyst before the command runs). Standard
library only.
"""

import functools

from pmtool import cli, insights_run, insights_store as st


def cmd_write(ctx, args):
    ctx.require_project()
    c = st.caller(ctx.conn, ctx.project)
    by = st.check(c, ctx.project, "start")
    r = insights_run.start(ctx.conn, ctx.project, kind="manual",
                           sprint=args.sprint, by=by, hint=ctx.repo)
    if args.wait and r["state"] == "running":
        r = insights_run.wait(ctx.conn, ctx.project, r["id"], args.wait)
    rec = insights_run.launch_info(ctx.project, r["id"]) or {}
    from pmtool.insights_store_cmd import fmt_run
    text = fmt_run(r)
    if r["state"] == "running":
        text += ("\nThe analyst is reading the project; its insights show "
                 "when it finishes (pm insights show).")
    if rec.get("log"):
        text += "\nlog: %s" % rec["log"]
    return {"run": r, "launch": insights_run._public(rec)}, text


def _close_with_insights(close):
    @functools.wraps(close)
    def cmd_sprint_close(ctx, args):
        retro, text = close(ctx, args)
        c = st.caller(ctx.conn, ctx.project)
        if c["as"] not in (st.YOU, st.PM):
            return retro, text
        res = insights_run.after_close(ctx.conn, ctx.project,
                                       retro.get("sprint"), c["as"],
                                       hint=ctx.repo)
        retro["insights"] = res
        line = insights_run.close_text(res)
        if line:
            text += "\n" + line
        return retro, text
    return cmd_sprint_close


def _show_with_insights(show):
    @functools.wraps(show)
    def cmd_project_show(ctx, args):
        row, text = show(ctx, args)
        cfg = insights_run.settings(ctx.conn, ctx.project)
        row["insights"] = {"auto": cfg["auto"], "max_turns": cfg["max_turns"],
                           "budget_usd": cfg["budget_usd"]}
        line = "  insights: %s (%s); at most %d turns and $%s a run" % (
            "written at each sprint close" if cfg["auto"]
            else "written only when asked (pm insights write)",
            "%s %s" % (insights_run.AUTO_KEY, "on" if cfg["auto"] else "off"),
            cfg["max_turns"], insights_run.budget_text(cfg["budget_usd"]))
        lines = text.split("\n")
        at = next((i for i, x in enumerate(lines)
                   if x.startswith("  updated: ")), len(lines))
        lines.insert(at, line)
        return row, "\n".join(lines)
    return cmd_project_show


def _wrap(sub, name, wrapper):
    p = sub.choices.get(name)
    if p is not None and p.get_default("func") is not None:
        p.set_defaults(func=wrapper(p.get_default("func")))


def register(subparsers):
    isub = cli.subcommands(subparsers, "insights")
    w = cli.add_command(isub, "write", cmd_write,
                        "you or the PM: start the analyst, who reads the "
                        "project and writes three to five checked insights")
    w.add_argument("--sprint", default=None, metavar="NAME",
                   help="the sprint it was started in (optional)")
    w.add_argument("--wait", type=float, default=0, metavar="SECONDS",
                   help="wait up to SECONDS for the run to finish")
    _wrap(cli.subcommands(subparsers, "sprint"), "close",
          _close_with_insights)
    _wrap(cli.subcommands(subparsers, "project"), "show",
          _show_with_insights)
