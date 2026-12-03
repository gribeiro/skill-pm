"""``pm run start|finish|list|attach|transcript|archive-transcript``:
record worker runs on a task and read their agent transcripts.

See :mod:`pmtool.runs` for how runs are stored and :mod:`pmtool.transcripts`
for transcripts.
"""

from pmtool import cli, db, run_handoff, runs, transcripts


def fmt_run(r):
    if r["finished"] is None:
        state = "open"
    else:
        state = "%s in %ss" % (r["outcome"], r["seconds"])
    bits = ["#%d" % r["run"], r["started"], state]
    if r.get("model"):
        bits.append("model: " + r["model"])
    if r.get("model_used") and r["model_used"] != r.get("model"):
        bits.append("ran on: " + r["model_used"])
    if r.get("runner"):
        bits.append("runner: " + runner_words(r))
    if r.get("verdict"):  # the reviewer's line: quoted for an agent
        from pmtool import ref_fence
        bits.append("verdict: " + ref_fence.quote(r["verdict"], 200))
    return "  ".join(bits)


SUBAGENT = "subagent"  # the runner a pm run start records


def runner_words(r):
    """``codex``, ``sub-agent in claude-code``, ``sub-agent``: how run
    ``r`` ran, for ``pm run list``."""
    if r.get("runner") != SUBAGENT:
        return r.get("runner") or ""
    return "sub-agent" + (" in " + r["host"] if r.get("host") else "")


def fmt_summary(s):
    return ("runs: %d  rework: %d  open: %s  total: %ss"
            % (s["runs"], s["rework"], "yes" if s["open"] else "no",
               s["total_seconds"]))


def routed_extra(ctx, t, route_ctx=None):
    """``(routed decision, run_start extra)``: what routing chose for task
    ``t`` (pmtool.routing), recorded on the run next to the model used."""
    from pmtool import routing
    if route_ctx is None:
        route_ctx = routing.load(ctx.conn, ctx.project)
    r = routing.decide(route_ctx, t)
    extra = {"routed_model": r["model"],
             "routed_by": r["by"] if r["rule"] is None
             else "rule %d" % r["rule"]}
    return r, extra


SESSION_NOTE = "runs on the session's own model (routed to %s)"


def cmd_run_start(ctx, args):
    from pmtool import plugin_trust, routing
    t = cli._get_task(ctx, args.slug)
    route_ctx = routing.load(ctx.conn, ctx.project)
    routed, extra = routed_extra(ctx, t, route_ctx)
    host = plugin_trust.host_kind()
    # pm worker launch records its own runner.
    extra.update(runner=SUBAGENT, host=host)
    use_session_model = args.as_subagent and host is not None
    if use_session_model:
        args.model = routing.HOST_DEFAULT[host]
        if args.note is None:
            args.note = SESSION_NOTE % routed["model"]
    elif args.model is None:
        args.model = routed["model"]
        if host is not None:
            plan = routing.launch_plan(route_ctx, args.model, host, t["slug"])
            if plan["how"] == "worker_launch":
                raise cli.PMError("%s is routed to %s: start it with %s"
                                  % (t["slug"], args.model, plan["command"]))
            if plan["how"] == "none":
                raise cli.PMError("%s is routed to %s, which can't start "
                                  "here: %s"
                                  % (t["slug"], args.model, plan["why"]))
            args.model = plan["model"]
    from pmtool import model_slots  # a model's own slots: refused when full
    model_slots.check(ctx.conn, ctx.project, args.model, t["slug"])
    from pmtool.plugins import boot
    boot.before_run_start(ctx, t, args)  # PMError on a plugin veto
    out = runs.start_run(ctx.conn, ctx.project, t["slug"], model=args.model,
                         note=args.note, force=args.force, extra=extra,
                         check_pool=True)
    out = dict(out, routed_model=extra["routed_model"],
               routed_by=extra["routed_by"], runner=extra["runner"],
               host=extra["host"], route_warnings=routed["warnings"])
    model = ("session's own model" if args.model is None
             else "model %s" % args.model)
    text = "started run #%d on %s (%s" % (out["run"], t["slug"], model)
    if args.model != routed["model"]:
        text += "; routed to %s, %s" % (routed["model"], routed["why"])
    else:
        text += ", %s" % routed["why"]
    text += ")"
    if use_session_model:
        text += ("\n" + SESSION_NOTE % routed["model"] +
                 ". pm records the model its transcript names (pm run attach)")
    for w in routed["warnings"]:
        text += "\nwarning: " + w
    if out["abandoned"]:
        text = ("abandoned run #%d; " % out["abandoned"]["run"]) + text
    if args.transcript:
        rec = transcripts.record(ctx.conn, ctx.project, t["slug"],
                                 args.transcript, run=out["run"])
        out = dict(out, transcript=rec["transcript"],
                   model_used=rec["model_used"])
        text += "\ntranscript: " + rec["transcript"] + _used_line(rec)
    return dict(out, slug=t["slug"]), text


def _used_line(rec):
    return ("\nran on: %s (named by the transcript)" % rec["model_used"]
            if rec.get("model_used") else "")


def cmd_run_finish(ctx, args):
    t = cli._get_task(ctx, args.slug)
    from pmtool import kb_run_records, kb_run_report
    report_path = getattr(args, "report", None)
    if args.replace_verdict:
        if report_path is not None:
            raise ValueError("--report requires --outcome")
        out = runs.replace_verdict(ctx.conn, ctx.project, t["slug"],
                                   args.verdict)
        return dict(out, slug=t["slug"]), "replaced verdict of run #%d on %s" % (
            out["run"], t["slug"])
    report = kb_run_report.read_file(report_path) if report_path is not None else None
    if args.outcome == "ok" and not args.no_move:
        with db.write_tx(ctx.conn):
            task = db.get_task(ctx.conn, ctx.project, t["slug"])
            out = runs.finish_run(ctx.conn, ctx.project, t["slug"],
                                  args.outcome, verdict=args.verdict,
                                  archive=False, report=report)
            run_handoff.move(ctx.conn, ctx.project, task, out["run"], "review")
            run = None if args.no_archive else next(
                r for r in runs.list_runs(ctx.conn, ctx.project, t["slug"])
                if r["run"] == out["run"])
        if run and run.get("transcript"):
            out["archive"] = transcripts.archive_run(
                ctx.conn, ctx.project, task, run)
    else:
        out = runs.finish_run(ctx.conn, ctx.project, t["slug"], args.outcome,
                              verdict=args.verdict,
                              archive=not args.no_archive, report=report)
    text = ("finished run #%d on %s: %s in %ss"
            % (out["run"], t["slug"], out["outcome"], out["seconds"]))
    rem = kb_run_records.reminder(out.get("kb"))
    if rem:
        text += "\n" + rem["text"]
    return dict(out, slug=t["slug"], kb_reminder=rem), \
        text + _archive_line(out.get("archive"))


def _archive_line(a):
    if not a:
        return ""
    if a.get("error"):
        return "\nwarning: transcript not archived: " + a["error"]
    return ("\ntranscript archived: %s (%d items%s)" % (
        a["path"], a["items"],
        ", %d oldest dropped" % a["dropped"] if a["dropped"] else "")) + \
        _used_line(a)


def cmd_run_attach(ctx, args):
    t = cli._get_task(ctx, args.slug)
    path = args.transcript
    if getattr(args, "codex_thread", None):
        from pmtool import transcript_codex
        path = transcript_codex.find(args.codex_thread)
    out = transcripts.record(ctx.conn, ctx.project, t["slug"], path,
                             run=args.run)
    text = "transcript of run #%d on %s: %s" % (out["run"], t["slug"],
                                                 out["transcript"])
    if not out["exists"]:
        text += " (the file doesn't exist yet)"
    return dict(out, slug=t["slug"]), text + _used_line(out)


def cmd_run_archive(ctx, args):
    t = cli._get_task(ctx, args.slug)
    rs = runs.list_runs(ctx.conn, ctx.project, t["slug"])
    r = transcripts._pick(rs, args.run)
    if not r.get("transcript"):
        raise ValueError("run #%d of %s has no transcript recorded (see "
                         "`pm run attach`)" % (r["run"], t["slug"]))
    out = transcripts.archive_run(ctx.conn, ctx.project, t, r)
    if out.get("error"):
        raise ValueError(out["error"])
    return dict(out, slug=t["slug"], run=r["run"]), _archive_line(out)[1:]


ROLE_LABEL = {"assistant": "agent", "user": "prompt", "thinking": "thinking",
              "tool": "result", "system": "system", "result": "result",
              "pm": "pm"}


def fmt_item(it, width=100):
    tool = it.get("tool") or {}
    if it["kind"] == "tool_call":
        head = "CALL %s" % tool.get("name")
        body = tool.get("summary") or ""
    elif it["kind"] in ("tool_result", "error"):
        head = ("ERROR" if it["kind"] == "error" else "OUT") + (
            " " + tool["name"] if tool.get("name") else "")
        body = " ".join(it["text"].split())
    elif it["kind"] == "output":
        return _fmt_output(it, width)
    elif it["kind"] == "exit":
        head = "EXIT" + (" (failed)" if it.get("error") else "")
        body = it["text"]
    else:
        head = {"final": "FINAL", "system": "SYS"}.get(
            it["kind"], ROLE_LABEL.get(it["role"], it["role"]).upper())
        body = " ".join(it["text"].split())
    if len(body) > width:
        body = body[:width - 3] + "..."
    ts = (it.get("ts") or "")[11:19]
    return ("%5d %-8s %-14s %s" % (it["i"], ts, head[:14], body)).rstrip()


OUTPUT_LINES = 12   # lines of an output block printed (head and tail)


def _fmt_output(it, width):
    """An output block: its lines under an OUTPUT header, indented; a long
    block shows its first and last lines around a count."""
    ts = (it.get("ts") or "")[11:19]
    lines = it["text"].split("\n")
    if len(lines) > OUTPUT_LINES:
        k = OUTPUT_LINES // 2
        lines = lines[:k] + ["[... %d more lines ...]"
                             % (len(lines) - 2 * k)] + lines[-k:]
    pad = " " * 15
    out = [("%5d %-8s %-14s" % (it["i"], ts, "OUTPUT")).rstrip()]
    for line in lines:
        line = line.rstrip()
        if len(line) > width:
            line = line[:width - 3] + "..."
        out.append((pad + line).rstrip())
    return "\n".join(out)


def cmd_run_transcript(ctx, args):
    t = cli._get_task(ctx, args.slug)
    tail = args.tail if args.tail and args.tail > 0 else None
    out = transcripts.get(ctx.conn, ctx.project, t["slug"], run=args.run,
                          tail=tail, limit=transcripts.PAGE_MAX)
    items = out["items"]
    while out["more"] and not tail:
        page = transcripts.get(ctx.conn, ctx.project, t["slug"],
                               run=out["run"]["run"], after=out["next"],
                               limit=transcripts.PAGE_MAX)
        if not page["items"]:
            break
        items += page["items"]
        out.update(next=page["next"], more=page["more"],
                   counts=page["counts"])
    out["items"] = items
    r = out["run"]
    head = "%s run #%d (%s)" % (t["slug"], r["run"],
                                "open" if r["open"] else "finished")
    if out["state"] == "missing":
        return out, "%s: %s" % (head, out["message"])
    c = out["counts"] or {}
    head += "  %s: %s\n%d messages, %d tool calls, %d errors" % (
        out["state"], out["source"], c.get("messages", 0),
        c.get("tool_calls", 0), c.get("errors", 0))
    if c.get("output"):
        head += ", %d output blocks" % c["output"]
    if not items:
        return out, head
    # The worker's own words: an agent reads them inside a fence.
    from pmtool import ref_fence
    body = "\n".join(fmt_item(it) for it in items)
    return out, head + "\n" + ref_fence.block(
        "The transcript's items", body, "what the worker and its tools "
        "wrote")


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
    model = s.add_mutually_exclusive_group()
    model.add_argument("--model", metavar="NAME",
                       help="record this model instead of following the "
                            "host's launch plan (see pm route SLUG)")
    model.add_argument("--as-subagent", action="store_true",
                       help="in an agent host, record a run on the session's "
                            "own model when the user asks for it")
    s.add_argument("--note", help="free text, e.g. what the run is for")
    s.add_argument("--force", action="store_true",
                   help="abandon an unfinished run first")
    s.add_argument("--transcript", metavar="PATH",
                   help="the worker's transcript (JSONL), e.g. the Agent "
                        "tool's output_file")

    f = cli.add_command(rsub, "finish", cmd_run_finish,
                        "record a run outcome or replace a verdict")
    f.add_argument("slug")
    mode = f.add_mutually_exclusive_group(required=True)
    mode.add_argument("--outcome", choices=runs.OUTCOMES)
    mode.add_argument("--replace-verdict", action="store_true",
                      help="replace the latest closed run's verdict")
    f.add_argument("--verdict", help="review verdict, one line")
    f.add_argument("--report", metavar="FILE",
                   help="record knowledge from a worker's final report")
    f.add_argument("--no-move", action="store_true",
                   help="keep the task's status and owner")
    f.add_argument("--no-archive", action="store_true",
                   help="don't keep a compacted copy of the transcript")

    a = cli.add_command(rsub, "attach", cmd_run_attach,
                        "record where a run's agent transcript is")
    a.add_argument("slug")
    where = a.add_mutually_exclusive_group(required=True)
    where.add_argument("--transcript", metavar="PATH")
    where.add_argument("--codex-thread", metavar="ID",
                       help="a Codex thread id: its session file under "
                            "~/.codex/sessions ($CODEX_HOME/sessions)")
    a.add_argument("--run", type=int,
                   help="run number (default: the open run, else the latest)")

    tr = cli.add_command(rsub, "transcript", cmd_run_transcript,
                         "show a run's agent transcript")
    tr.add_argument("slug")
    tr.add_argument("--run", type=int, help="run number (default: the "
                    "latest run with a transcript)")
    tr.add_argument("--tail", type=int, metavar="N", help="last N items")

    ar = cli.add_command(rsub, "archive-transcript", cmd_run_archive,
                         "keep a compacted copy of a run's transcript next "
                         "to the DB")
    ar.add_argument("slug")
    ar.add_argument("--run", type=int, help="run number (default: the "
                    "latest run with a transcript)")

    l = cli.add_command(rsub, "list", cmd_run_list, "list a task's runs")
    l.add_argument("slug")
