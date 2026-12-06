"""``pm qa checklist|status|report|delivered|plan``: QA at sprint end.

See :mod:`pmtool.qa` for the project option (``pm project set --qa``) and
the QA task ``pm sprint close`` generates.
"""

import os

from pmtool import cli, db, gitops, qa, ref_fence, sprint_text


def cmd_qa_checklist(ctx, args):
    text = qa.checklist_template()
    return {"path": qa.CHECKLIST_PATH, "template": text}, text.rstrip("\n")


def _bug(t):
    return {"slug": t["slug"], "title": t["title"], "priority": t["priority"],
            "status": t["status"], "sprint": t["sprint"]}


def cmd_qa_status(ctx, args):
    ctx.require_project()
    cfg = qa.settings(ctx.conn, ctx.project)
    tasks = {t["slug"]: t for t in db.list_tasks(ctx.conn, ctx.project)}
    rows = []
    for s in db.list_sprints(ctx.conn, ctx.project):
        # Under its name or one it had (pm sprint rename keeps the slug
        # and the report's path).
        names = qa.names_of(ctx.conn, ctx.project, s["name"])
        found = next((n for n in names if qa.task_slug(n) in tasks), None)
        slug = qa.task_slug(found or s["name"])
        t = tasks.get(slug)
        full = next((tasks[qa.full_slug(n)] for n in names
                     if qa.full_slug(n) in tasks), None)
        rows.append({"sprint": s["name"], "sprint_status": s["status"],
                     "task": slug if t else None,
                     "task_status": t["status"] if t else None,
                     "task_sprint": t["sprint"] if t else None,
                     "report": qa.report_path(found or s["name"]),
                     "full_task": full["slug"] if full else None,
                     "full_task_status": full["status"] if full else None})
    bugs = [t for t in tasks.values()
            if db.has_labels(t, [qa.LABEL, "bug"])]
    bugs.sort(key=lambda t: (t["priority"], t["slug"]))
    cap = qa.budget(ctx.conn, ctx.project)
    data = {"project": ctx.project, "qa": cfg, "qa_budget": cap,
            "sprints": rows,
            "bugs": {"open": [_bug(t) for t in bugs if t["status"] != "done"],
                     "closed": [_bug(t) for t in bugs
                                if t["status"] == "done"]}}
    lines = [qa.fmt_settings(cfg), qa.fmt_budget(cap)]
    for r in rows:
        if r["task"]:
            state = "%s %s" % (r["task"], r["task_status"])
        elif r["sprint_status"] == "closed":
            state = "no QA task"
        else:
            state = "-"
        if r["full_task"]:
            state += "; full regression %s %s" % (r["full_task"],
                                                  r["full_task_status"])
        lines.append("  %s (%s): %s" % (sprint_text.named(r["sprint"],
                                                          quoted=False),
                                        r["sprint_status"], state))
    ob, cb = data["bugs"]["open"], data["bugs"]["closed"]
    lines.append("bugs (qa + bug): %d open, %d closed" % (len(ob), len(cb)))
    lines += ["  %s %s [%s] %s" % (b["priority"], b["slug"], b["status"],
                                   ref_fence.quote(b["title"], 200))
              for b in ob]
    return data, "\n".join(lines)


def cmd_qa_report(ctx, args):
    ctx.require_project()
    s = db.get_sprint(ctx.conn, ctx.project, " ".join(args.sprint.split()))
    if s is None:
        raise KeyError("no sprint %s in project %r"
                       % (sprint_text.named(args.sprint), ctx.project))
    # The report of a renamed sprint is under the name it had then.
    root = ctx.repo_root()
    paths = [os.path.join(root, qa.report_path(n))
             for n in qa.names_of(ctx.conn, ctx.project, s["name"])]
    path = next((p for p in paths if os.path.isfile(p)), paths[0])
    exists = os.path.isfile(path)
    data = {"sprint": s["name"], "path": path if exists else None,
            "expected": path, "exists": exists}
    return data, path if exists else "no QA report yet (expected at %s)" \
        % path


def _closed_name(ctx, sprint):
    """The sprint ``pm qa plan|delivered`` act on: ``sprint`` as typed,
    on one line, or the most recently closed one."""
    if sprint is not None:
        return " ".join(sprint.split())
    closed = [s for s in db.list_sprints(ctx.conn, ctx.project)
              if s["status"] == "closed"]
    if not closed:
        raise cli.PMError("no closed sprint in project %r" % ctx.project)
    return max(closed, key=lambda s: (s["closed"] or "", s["id"]))["name"]


def cmd_qa_delivered(ctx, args):
    """Every task a closed sprint delivered for QA, with its merge and its
    done definition in full: what a QA task's detail may leave out.
    Reads only; QA need not be on."""
    ctx.require_project()
    name = _closed_name(ctx, args.sprint)
    s = db.get_sprint(ctx.conn, ctx.project, name)
    if s is None:
        raise KeyError("no sprint %s in project %r"
                       % (sprint_text.named(name), ctx.project))
    if s["status"] != "closed":
        raise ValueError("sprint %s is not closed: what it delivered is "
                         "known at its close" % sprint_text.named(s["name"]))
    squad = qa.settings(ctx.conn, ctx.project)["squad"]
    rows = qa.delivered_tasks(ctx.conn, ctx.project, s, squad, cap=None)
    data = {"sprint": s["name"], "count": len(rows), "delivered": rows}
    label = sprint_text.named(s["name"], quoted=False)
    if not rows:
        return data, ("%s delivered nothing to test (QA tasks don't count)"
                      % label)
    head = "%s delivered %d task(s) to test, each with its done " \
        "definition in full" % (label, len(rows))
    body = "\n".join(
        "- %s: %s (merged %s)\n  done definition: %s"
        % (d["slug"], d["title"], (d["merge_sha"] or "?")[:12],
           d["done_definition"]) for d in rows)
    return data, ref_fence.block(
        head, body, "the tasks' titles and details, as the PM and workers "
        "wrote them", plain=head + ":\n" + body)


def cmd_qa_plan(ctx, args):
    ctx.require_project()
    name = _closed_name(ctx, args.sprint)
    plan = qa.plan_full if args.full else qa.plan_after_close
    q = plan(ctx.conn, ctx.project, name, repo=gitops.repo_root(ctx.repo))
    if q is None:
        raise cli.PMError("QA is off for project %r; turn it on with "
                          "`pm project set --qa`" % ctx.project)
    return q, "\n".join(qa.fmt_plan(q))


def register(subparsers):
    p = cli.add_command(subparsers, "qa", None,
                        "QA at sprint end (pm project set --qa)")
    qsub = p.add_subparsers(dest="qa_cmd", metavar="COMMAND", required=True)
    cli.add_command(qsub, "checklist", cmd_qa_checklist,
                    "print the built-in QA checklist template (copy it to "
                    "%s)" % qa.CHECKLIST_PATH)
    cli.add_command(qsub, "status", cmd_qa_status,
                    "QA tasks per sprint and the qa + bug tasks, open and "
                    "closed")
    r = cli.add_command(qsub, "report", cmd_qa_report,
                        "path of a sprint's QA report (docs/qa/<sprint>.md) "
                        "if it exists")
    r.add_argument("sprint", metavar="SPRINT")
    dl = cli.add_command(qsub, "delivered", cmd_qa_delivered,
                         "every task a closed sprint delivered, with its "
                         "merge and its done definition in full (what a QA "
                         "task's detail may leave out)")
    dl.add_argument("sprint", nargs="?", metavar="SPRINT",
                    help="default: the most recently closed sprint")
    pl = cli.add_command(qsub, "plan", cmd_qa_plan,
                         "add the QA task for a closed sprint, as "
                         "`pm sprint close` does with QA on (idempotent)")
    pl.add_argument("sprint", nargs="?", metavar="SPRINT",
                    help="default: the most recently closed sprint")
    pl.add_argument("--full", action="store_true",
                    help="add the full regression task qa-full-<sprint> "
                         "(every suite) instead, for a release; a sprint "
                         "close never adds it (idempotent)")
