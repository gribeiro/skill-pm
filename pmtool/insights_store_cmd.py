"""``pm insights <command>``: the Insights store's commands
(:mod:`pmtool.insights_store`; contract in ``docs/insights-store.md``)::

    pm insights runs [--limit N]          (everyone: the analyst's runs)
    pm insights show [RUN]                (everyone: the newest done run's
                                           insights, or run RUN's)
    pm insights history KEY               (everyone: a conclusion across runs)
    pm insights add --data JSON|--file F  (the analyst run: one insight,
                                           checked, then stored)
    pm insights say TEXT                  (the analyst run: what it reads now)
    pm insights done                      (the analyst run: its run is done)
    pm insights fail REASON [--run N]     (the analyst, you or the PM: the
                                           run stops; nothing it wrote kept)

``pm insights`` alone is still the findings (:mod:`pmtool.insights_cli`,
which calls :func:`add_to`; this module isn't a ``*_cli`` plugin, whose
``register`` would add a top-level command). Who may run what comes from
who the caller is (``insights_store.caller``), never from a flag. Every
command takes ``--json``. Standard library only.
"""

import re
import sys

from pmtool import cli, insights_store as st, ref_fence, sprint_text

Q = ref_fence.quote  # an agent reads the analyst's words quoted

_CITE = re.compile(r"\{\{([^{}|]+)\|[^{}|]+\}\}")


# ---------------------------------------------------------------- text

def day(ts):
    """``29 Nov`` from an ISO timestamp (the findings' format)."""
    from pmtool import findings
    return findings._day(ts) if ts else "?"


def plain(text):
    """Prose with the ``{{text|receipt}}`` marks taken out."""
    return _CITE.sub(lambda m: m.group(1), text or "")


def also_on(history):
    """``Also on 27 Nov and 28 Nov`` from an insight's history (newest
    first), or "" when the conclusion is new."""
    days = []
    for h in reversed(history):
        d = day(h["at"])
        if d not in days:
            days.append(d)
    if not days:
        return ""
    more, days = len(days) - 3, days[-3:]
    if more > 0:
        days = days + ["%d earlier day%s" % (more, "" if more == 1 else "s")]
    return "Also on " + (days[0] if len(days) == 1 else
                         ", ".join(days[:-1]) + " and " + days[-1])


_NOUNS = {"finding": ("finding", "findings"),
          "qa": ("QA report", "QA reports"),
          "kb": ("knowledge base entry", "knowledge base entries"),
          "doc": ("doc", "docs"), "code": ("place in the code",
                                           "places in the code"),
          "task": ("task", "tasks")}


def _rests_on(prov):
    """``Rests on sprint figures, 4 QA reports and 1 doc.``"""
    bits = ["sprint figures" if p["type"] == "stat" else "%d %s" % (
        p["n"], _NOUNS[p["type"]][p["n"] != 1]) for p in prov]
    if not bits:
        return ""
    return "Rests on " + (bits[0] if len(bits) == 1 else
                          ", ".join(bits[:-1]) + " and " + bits[-1]) + "."


def fmt_run(r):
    head = "run #%d [%s] %s, started %s by %s" % (
        r["id"], r["state"], "at a sprint close (%s)" % sprint_text.named(r["sprint"], quoted=False)
        if r["kind"] == "close" else "by hand", r["started"], r["by"])
    bits = ["%d insight%s" % (r["insights"], "" if r["insights"] == 1
                              else "s")]
    if r["dropped"]:
        bits.append("%d dropped by the check" % r["dropped"])
    if r["ended"]:
        bits.append("ended %s" % r["ended"])
    if r["cost_usd"] is not None:
        bits.append("$%.2f" % r["cost_usd"])
    if r["turns"] is not None:
        bits.append("%d turns" % r["turns"])
    out = head + "; " + ", ".join(bits)
    if r["state"] == "failed" and r["reason"]:
        out += "\n      stopped: " + Q(r["reason"], 300)
    elif r["state"] == "running" and r["activity"]:
        out += "\n      reading: " + Q(r["activity"])
    return out


def fmt_insight(i, user=None):
    """An insight. An agent reads the headline quoted and the rest (the
    analyst's facts, reasons, actions and receipts, the user's words on
    it) inside one reference-data fence."""
    if user is None:
        user = ref_fence.for_user()
    body = _insight_lines(i)
    head = "%d. %s  [%s, #%d]" % (i["rank"], Q(i["headline"], 200, user),
                                   i["key"], i["id"])
    if user or not body:
        return "\n".join([head] + body)
    return "\n".join([head, ref_fence.wrap(
        "   The insight's text", "\n".join(body),
        "what the analyst wrote, and the user's words on it")])


def _insight_lines(i):
    out = []
    line = " ".join(x for x in (_rests_on(i["provenance"]),
                                also_on(i["history"])
                                and also_on(i["history"]) + ".") if x)
    if line:
        out.append("   " + line)
    if i.get("changed"):
        out.append("   Raised again after you %s it: %s" % (
            "marked wrong" if ((i["changed"].get("after") or {}).get(
                "state")) == "wrong" else "dismissed",
            plain(i["changed"]["text"])))
    if i["state"] != "open":
        f = i["folded"]
        out.append("   %s on %s%s" % (
            "You dismissed this" if i["state"] == "dismissed"
            else "You marked this wrong", day(f["at"]),
            ': "%s"' % f["text"] if f["text"] else ""))
        return out
    out.append("   " + plain(i["facts"]))
    if i["why"]:
        out.append("   Why. " + plain(i["why"]))
    if i["change"]:
        out.append("   What to change. " + plain(i["change"]))
    for a in i["actions"]:
        out.append("   action %d, %s: %s" % (a["index"] + 1, a["label"],
                                             a["title"]))
    from pmtool.insights_reactions_cmd import acted_line
    for a in i["acted"]:
        out.append("   " + acted_line(a))
    for r in i["receipts"]:
        out.append("   receipt %s, %s: %s%s" % (
            r["id"], r["kind"], r["title"],
            " (%s)" % r["where"] if r.get("where") else ""))
    if i.get("thread"):
        from pmtool.insights_ask_cmd import question_lines
        out.append("   Questions (%d of %d asked):" % (
            i["ask"]["used"], i["ask"]["max"]))
        for q in i["thread"]:
            out += question_lines(q, "   ")
    return out


def fmt_show(v):
    out = []
    latest, run = v["latest"], v["run"]
    if run is None:
        out.append("Insights for %s: none yet (the analyst writes them at a "
                   "sprint close)" % v["project"])
    else:
        n = len(v["insights"])
        out.append("Insights for %s: %d conclusion%s the analyst wrote on %s "
                   "(run #%d)" % (v["project"], n, "" if n == 1 else "s",
                                  day(run["ended"]), run["id"]))
        if not n:
            out.append("The analyst found nothing worth a conclusion.")
    if latest and (run is None or latest["id"] != run["id"]):
        if latest["state"] == "running":
            out.append("The analyst is reading the project (run #%d)%s. "
                       "Started %s." % (latest["id"], ": " + Q(latest[
                           "activity"]) if latest["activity"] else "",
                           latest["started"]))
        elif latest["state"] == "failed":
            out.append("The analyst stopped before it finished (run #%d): "
                       "%s. Nothing it wrote was kept." % (
                           latest["id"], Q(latest["reason"], 300)
                           if latest["reason"] else "no reason"))
    for i in v["insights"]:
        out += ["", fmt_insight(i)]
    return "\n".join(out)


# ---------------------------------------------------------------- commands

def _who(ctx, action):
    ctx.require_project()
    c = st.caller(ctx.conn, ctx.project)
    return c, st.check(c, ctx.project, action)


def _target(ctx, c, given):
    """The run a write is for: the analyst's own; else ``--run`` or the
    running one."""
    if c["as"] == st.ANALYST:
        if not c["run"]:
            raise st.Refused("%s must hold the run id this analyst writes "
                             "into" % st.ENV)
        return c["run"]
    if given is not None:
        return given
    r = st.running_run(ctx.conn, ctx.project)
    if r is None:
        raise ValueError("no insights run is running in %s" % ctx.project)
    return r["id"]


def _input(args):
    from pmtool import assistant
    if args.data is not None:
        return assistant.load_input(args.data)
    if args.file == "-":
        return assistant.load_input(sys.stdin.read())
    with open(args.file, encoding="utf-8") as f:
        return assistant.load_input(f.read())


def _settle(ctx):
    """Settle a run whose process ended (the reader's side:
    pmtool.insights_run.reconcile)."""
    from pmtool import insights_ask_run, insights_run
    insights_run.reconcile(ctx.conn, ctx.project)
    insights_ask_run.reconcile(ctx.conn, ctx.project)


def cmd_runs(ctx, args):
    _who(ctx, "show")
    _settle(ctx)
    runs = st.list_runs(ctx.conn, ctx.project, limit=args.limit)
    text = "\n".join(fmt_run(r) for r in runs) or \
        "no insights runs yet in %s" % ctx.project
    return {"project": ctx.project, "runs": runs}, text


def cmd_show(ctx, args):
    _who(ctx, "show")
    _settle(ctx)
    v = st.show(ctx.conn, ctx.project, run=args.run)
    return v, fmt_show(v)


def cmd_history(ctx, args):
    _who(ctx, "show")
    h = st.history(ctx.conn, ctx.project, args.key)
    if not h["insights"]:
        return h, "no finished run has a conclusion with key %s" % args.key
    lines = ["%s, in %d run%s:" % (args.key, len(h["insights"]), "" if len(
        h["insights"]) == 1 else "s")]
    for o in h["insights"]:
        lines.append("  %s, run #%d, rank %d, %s: %s" % (
            day(o["at"]), o["run"], o["rank"], o["state"],
            Q(o["headline"], 200)))
    return h, "\n".join(lines)


def _dropped(conn, project, rid, key):
    return conn.execute(
        "SELECT 1 FROM events WHERE project = ? AND kind = 'insight_run' AND"
        " json_extract(data, '$.action') = 'dropped' AND json_extract(data,"
        " '$.run') = ? AND json_extract(data, '$.key') = ? LIMIT 1",
        (project, rid, key)).fetchone() is not None


def cmd_add(ctx, args):
    c, by = _who(ctx, "add")
    rid = _target(ctx, c, None)
    run = st.get_run(ctx.conn, ctx.project, rid)
    clean = st.clean_insight(_input(args))
    if _dropped(ctx.conn, ctx.project, rid, clean["key"]):
        # Refused twice: dropped for this run, whatever a third try says.
        raise ValueError("insight %s was dropped earlier in this run (the "
                         "check refused it twice): it is not stored. Don't "
                         "send it again; carry on with the others"
                         % clean["key"])
    problems = st.verify(ctx.conn, ctx.project, run, clean, repo=ctx.repo)
    if problems:
        res = st.refuse_insight(ctx.conn, ctx.project, rid, clean["key"],
                                problems, by=by)
        raise ValueError("insight %s was not stored: %s. %s" % (
            clean["key"], "; ".join(problems),
            "It was refused twice, so it is dropped: the run notes it"
            if res["dropped"] else
            "Fix it and send it once more; a second refusal drops it"))
    ins = st.add_insight(ctx.conn, ctx.project, rid, clean, by=by)
    return {"insight": ins, "run": st.get_run(ctx.conn, ctx.project, rid)}, \
        "stored insight #%d (%s) at rank %d in run #%d" % (
            ins["id"], ins["key"], ins["rank"], rid)


def cmd_say(ctx, args):
    c, by = _who(ctx, "activity")
    text = sys.stdin.read() if args.text == "-" else args.text
    r = st.set_activity(ctx.conn, ctx.project, _target(ctx, c, None), text,
                        by=by)
    return {"run": r}, "run #%d: reading %s" % (r["id"], Q(r["activity"]))


def cmd_done(ctx, args):
    c, by = _who(ctx, "finish")
    rid = _target(ctx, c, args.run)
    r = st.get_run(ctx.conn, ctx.project, rid)
    if r["state"] == "running" and not r["insights"] and r["dropped"]:
        # Every insight was dropped by the check: the run fails, so the
        # previous insights stay on the page and the band says why.
        from pmtool import insights_run
        r = st.fail_run(ctx.conn, ctx.project, rid,
                        insights_run.finish_text(r), by=by)
        return {"run": r}, "run #%d stopped: %s; nothing it wrote was " \
            "kept" % (r["id"], Q(r["reason"], 300))
    r = st.finish_run(ctx.conn, ctx.project, rid, by=by)
    return {"run": r}, "run #%d is done: %d insight%s now show" % (
        r["id"], r["insights"], "" if r["insights"] == 1 else "s")


def cmd_fail(ctx, args):
    c, by = _who(ctx, "fail")
    r = st.fail_run(ctx.conn, ctx.project, _target(ctx, c, args.run),
                    args.reason, by=by)
    return {"run": r}, "run #%d stopped: %s; nothing it wrote was kept" % (
        r["id"], Q(r["reason"], 300))


# ---------------------------------------------------------------- parser

def add_to(p):
    """Add the store's commands under ``pm insights`` (called by
    :func:`pmtool.insights_cli.register`)."""
    sub = p.add_subparsers(dest="insights_cmd", metavar="COMMAND")
    r = cli.add_command(sub, "runs", cmd_runs,
                        "the analyst's runs, newest first")
    r.add_argument("--limit", type=int, default=20, metavar="N")
    s = cli.add_command(sub, "show", cmd_show,
                        "the analyst's conclusions: the newest finished "
                        "run's, or run RUN's")
    s.add_argument("run", nargs="?", default=None, type=int, metavar="RUN")
    h = cli.add_command(sub, "history", cmd_history,
                        "one conclusion (by its key) across the runs")
    h.add_argument("key")
    a = cli.add_command(sub, "add", cmd_add,
                        "the analyst run only: one insight for its run, "
                        "checked before it is stored")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", metavar="PATH", help="JSON file ('-' reads "
                                                  "stdin)")
    g.add_argument("--data", metavar="JSON", help="the JSON itself")
    y = cli.add_command(sub, "say", cmd_say,
                        "the analyst run only: what it is reading now")
    y.add_argument("text", help="e.g. 'QA reports, 4 of 7' ('-' reads "
                                "stdin)")
    d = cli.add_command(sub, "done", cmd_done,
                        "the analyst run: its run is finished and its "
                        "insights show")
    d.add_argument("--run", type=int, default=None, metavar="N",
                   help="you or the PM: the run (default: the running one)")
    f = cli.add_command(sub, "fail", cmd_fail,
                        "stop a running run with a reason; nothing it wrote "
                        "is kept")
    f.add_argument("reason")
    f.add_argument("--run", type=int, default=None, metavar="N",
                   help="you or the PM: the run (default: the running one)")
    # pm insights dismiss|wrong|undo|act|memory: what you do about an
    # insight (pmtool.insights_reactions_cmd, insights-reactions).
    from pmtool import insights_reactions_cmd
    insights_reactions_cmd.add_to(sub)
    # pm insights ask|answer: a question about an insight and the analyst's
    # checked answer (pmtool.insights_ask_cmd, insights-dialogue).
    from pmtool import insights_ask_cmd
    insights_ask_cmd.add_to(sub)
    # pm insights plugins: repeated work a plugin could take over
    # (pmtool.plugin_suggest_cmd, docs/spikes/plugin-suggestions.md).
    from pmtool import plugin_suggest_cmd
    plugin_suggest_cmd.add_to(sub)
