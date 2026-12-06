"""Terminal commands for Skill board saved job runs (registered by
:mod:`pmtool.skill_cli`; docs/skill-board.md, sections 2 and 9).

``run``, ``stop`` and ``answer`` are the user's (``pm_gate.USER_ONLY``):
an agent, the PM included, gets ``history`` and ``result`` only, and a
saved job run never reaches this parser (``cli.main`` sends it to
:mod:`pmtool.skill_commands`). The answers are the API's JSON."""

from pmtool import cli, ref_fence, skill_results, skill_runtime, skills
from pmtool import text_mask
from pmtool.skill_cli import read_json


def _call(ctx, fn, *args, **kwargs):
    ctx.require_project()
    try:
        return fn(*args, **kwargs)
    except skills.Invalid as e:
        if not ctx.json:
            raise
        ctx.exit_code = cli._fail(str(e), False)
        return {"error": str(e), "field": e.field}
    except skill_runtime.Stale as e:
        if not ctx.json:
            raise
        ctx.exit_code = cli._fail(str(e), False)
        return {"error": str(e), "stale": True}


def _run_number(value):
    return skills.decimal("run", value)


def cmd_run(ctx, args):
    out = _call(ctx, skill_runtime.start, ctx.conn, ctx.project, args.slug,
                skills.decimal("revision", args.revision), hint=ctx.repo)
    if "error" in out:
        return out, ""
    text = "Started run #%d" % out["id"]
    if out["state"] == "failed":
        text += " (%s)" % skill_results.reason_text(out["reason"])
    return {"run": out}, text


def cmd_stop(ctx, args):
    run_id = _run_number(args.run)
    ctx.require_project()
    before = skill_results.get_row(ctx.conn, ctx.project, run_id)["state"]
    out = skill_runtime.stop(ctx.conn, ctx.project, run_id)
    if before in skill_results.TERMINAL:
        text = skill_results.state_label(out["state"])
    else:
        text = "Stop requested for run #%d" % run_id
    return {"run": out}, text


def cmd_history(ctx, args):
    ctx.require_project()
    limit = skill_results.HISTORY_LIMIT if args.limit is None else \
        skills.decimal("limit", args.limit)
    before = None if args.before is None else _run_number(args.before)
    skill_runtime.reconcile(ctx.conn, ctx.project)
    out = _call(ctx, skill_results.history, ctx.conn, ctx.project, args.slug,
                before, limit)
    if "error" in out:
        return out, ""
    lines = [skill_results.summary_line(r) for r in out["runs"]]
    if out["next_before"]:
        lines.append("More: pm skill history%s --before %d" % (
            " " + args.slug if args.slug else "", out["next_before"]))
    return out, "\n".join(lines) or "No runs yet."


def result_text(run):
    """The result as text for any reader: the agent's and the user's words
    fenced as data."""
    lines = ["Run #%d of %s: %s" % (run["id"], ref_fence.quote(
        run["title"] or ""), skill_results.state_label(run["state"]))]
    why = skill_results.reason_text(run["reason"])
    if why:
        lines.append(why)
    lines.append("Model: %s (%s)" % (run["model"], run["runner"]))
    lines.append("Started: %s%s" % (run["started"], "; ended: %s" %
                                    run["ended"] if run["ended"] else ""))
    lines.append("Limits: %d minutes; %s" % (
        run["max_minutes"] or 0,
        skill_results.spend_limit_label(run["budget_cents"])))
    lines.append("Usage: %s; %s" % (skill_results.tokens_label(run["usage"]),
                                    skill_results.cost_label(run["usage"])))
    words = []
    if run["result"]:
        words.append(run["result"]["summary"])
        if run["result"]["detail"]:
            words.append(run["result"]["detail"])
    if run["question"]:
        words.append("Question: " + run["question"]["text"])
    if run["answer"]:
        words.append("Answer: " + run["answer"]["text"])
    if run.get("diagnostic"):
        words.append(run["diagnostic"])
    if words:
        lines.append(ref_fence.block("Saved job run #%d" % run["id"],
                                     "\n\n".join(words),
                                     "the run's result, question and answer"))
    lines.append("Changes:")
    lines += ["  %s %s %s%s" % (l["kind"], l["ref"], l["action"],
                                "" if l["available"] else " (Unavailable)")
              for l in run["links"]] or ["  No changes recorded."]
    return "\n".join(lines)


def cmd_result(ctx, args):
    run_id = _run_number(args.run)
    ctx.require_project()
    skill_results.get_row(ctx.conn, ctx.project, run_id)
    skill_runtime.settle(ctx.conn, ctx.project, run_id)
    run = skill_results.public(
        ctx.conn, skill_results.get_row(ctx.conn, ctx.project, run_id))
    return {"run": run}, result_text(run)


def cmd_answer(ctx, args):
    run_id = _run_number(args.run)
    # A JSON escape can use six file bytes for one answer byte. Round up
    # and leave room for the rest of the object and a one-byte overflow.
    max_kib = skill_runtime.ANSWER_BYTES * 6 // 1024 + 2
    body = read_json(args.file, max_kib=max_kib)
    writer = text_mask.cli_writer()
    out = _call(ctx, skill_runtime.answer, ctx.conn, ctx.project, run_id,
                body, writer, hint=ctx.repo)
    if "error" in out:
        return out, ""
    text_mask.cli_warn(writer, (out.get("answer") or {}).get("text"))
    return {"run": out}, "Answer saved for run #%d" % run_id


def cmd_undo(ctx, args):
    from pmtool import skill_source_outputs
    out = _call(ctx, skill_source_outputs.undo, ctx.conn, ctx.project,
                _run_number(args.run))
    if "error" in out:
        return out, ""
    return out, "Undid %d Knowledge entries and %d Triage items." % (
        out["knowledge"], out["triage"])


def register(commands):
    undo = cli.add_command(commands, "undo", cmd_undo, "Undo additions from a source run")
    undo.add_argument("run", metavar="RUN")
    run = cli.add_command(commands, "run", cmd_run, "Start a saved job run")
    run.add_argument("slug", metavar="SLUG")
    run.add_argument("--revision", metavar="N", required=True)
    stop = cli.add_command(commands, "stop", cmd_stop, "Stop a saved job run")
    stop.add_argument("run", metavar="RUN")
    hist = cli.add_command(commands, "history", cmd_history,
                           "List saved job runs, newest first")
    hist.add_argument("slug", metavar="SLUG", nargs="?")
    hist.add_argument("--before", metavar="RUN")
    hist.add_argument("--limit", metavar="N")
    res = cli.add_command(commands, "result", cmd_result,
                          "Show a saved job run's result")
    res.add_argument("run", metavar="RUN")
    ans = cli.add_command(commands, "answer", cmd_answer,
                          "Answer a saved job run's question")
    ans.add_argument("run", metavar="RUN")
    ans.add_argument("--file", metavar="PATH", required=True,
                     help="JSON {ask_id,text} file or - for stdin")
