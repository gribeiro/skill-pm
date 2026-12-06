"""``pm squad ...`` commands and ``pm status --squads``.

Registered through ``cli.PLUGINS``; the DB side lives in
:mod:`pmtool.squads`.
"""

import os

from pmtool import (cli, db, ref_fence, squad_merge, squad_runtime, squads,
                    text_mask)


def fmt_squad(sq):
    bits = [sq["status"], "max %d workers" % sq["max_workers"],
            sq["worker_model"]]
    if sq.get("archived"):
        bits.insert(0, "archived %s" % sq["archived_at"])
    if sq.get("lead_pid"):
        bits.append("lead pid %s" % sq["lead_pid"])
    line = "%s  (%s)" % (sq["name"], "; ".join(bits))
    if sq.get("goal"):  # an agent reads the goal quoted
        line += "  " + ref_fence.quote(sq["goal"], 200)
    return line


def fmt_type(t):
    """A squad's type for its text output: the name (quoted for an agent
    when it isn't a plain slug), what it delivers and how it is reviewed,
    then the problem, if any, on its own line."""
    if not t:
        return []
    name = ref_fence.name(t["name"]) if t["name"] else "(none)"
    bits = []
    if t.get("default"):
        bits.append("the default")
    if t.get("delivers"):
        bits.append("%s; delivers %s; reviewed by %s" % (
            "built in" if t["built_in"] else "not built in", t["delivers"],
            ", ".join(t["review"])))
    acc = t.get("acceptance") or {}
    if acc.get("state") in ("accepted", "not accepted", "changed"):
        bits.append(acc["state"])
    out = ["  type: %s%s" % (name, " (%s)" % "; ".join(bits) if bits
                             else "")]
    out += fmt_grants(t)
    if t.get("problem"):
        out.append("    %s: %s" % ("can't be used" if not t["usable"]
                                   else "note", t["problem"]))
    return out


def fmt_grants(t):
    """The squad's tools line: what its type asks for, what you granted,
    what is missing (nothing when neither asks nor grants)."""
    g = (t or {}).get("grants") or {}
    if not g.get("needed") and not g.get("granted"):
        return []
    line = "    tools: needs %s; granted %s; missing %s" % (
        ", ".join(g["needed"]) or "nothing",
        ", ".join(g["granted"]) or "nothing",
        ", ".join(g["missing"]) or "nothing")
    if g.get("adds"):
        line += " (the launch adds %s)" % ", ".join(g["adds"])
    return [line]


def fmt_squad_full(sq):
    lines = ["squad: %s" % sq["name"],
             "  status: %s  max_workers: %s  worker_model: %s"
             % (sq["status"], sq["max_workers"], sq["worker_model"])]
    lines += fmt_type(sq.get("type"))
    if sq.get("archived"):
        lines.append("  archived: %s (pm squad restore %s brings it back)"
                     % (sq["archived_at"], sq["name"]))
    if sq.get("goal"):
        lines.append("  goal: %s" % ref_fence.quote(sq["goal"], 300))
    lines.append("  scope: %s" % (", ".join(sq["scope"]) or "(none)"))
    if sq.get("lead_session") or sq.get("lead_pid"):
        lines.append("  lead: session %s  pid %s"
                     % (sq.get("lead_session") or "-",
                        sq.get("lead_pid") or "-"))
    lines.append("  created: %s  updated: %s" % (sq["created"], sq["updated"]))
    return "\n".join(lines)


def stop_words(ctx, r):
    """Why row ``r``'s lead stopped, as :func:`fmt_rollup_row` and ``pm
    squad ps`` print it (:func:`pmtool.squad_reach.stop_text`: a QA
    squad's budget cap is the user's to raise); None when the row has
    no stop reason."""
    if r.get("stop_reason") not in squad_runtime.STOP_TEXT:
        return None
    from pmtool import squad_reach
    return squad_reach.stop_text(ctx.conn, ctx.project, r["name"],
                                 r["stop_reason"], budget=r.get("budget"))


def fmt_rollup_row(r, stop=None):
    """``stop``: :func:`stop_words` (default: the plain STOP_TEXT)."""
    c = r["counts"]
    head = r["name"] if r["supervisor"] else "%s [%s]" % (
        r["name"], ("archived, " if r.get("archived") else "")
        + lead_state(r))
    # The row's counts are lanes (board_rows subtracts); pm status's text
    # leaves the done duplicates out of done, as every other count.
    dups = r.get("duplicates", 0)
    counts = cli._fmt_counts(dict(c, done=c.get("done", 0) - dups), dups)
    line = "%s: %s; %d ready" % (head, counts, len(r["ready"]))
    if r["needs_you"]:
        line += "; needs you %d (%s)" % (r["needs_you"],
                                         ", ".join(r["needs_you_tasks"]))
    if r.get("escalations"):
        line += "; escalations %d (%s)" % (r["escalations"],
                                           ", ".join(r["escalation_tasks"]))
    if r["in_progress"]:
        line += "; in progress: " + ", ".join(r["in_progress"])
    if r.get("ready_to_close"):
        line += "; ready to close: " + ", ".join(r["ready_to_close"])
    if r.get("needs_resume"):
        line += "; resume: " + r["resume_cmd"]
        if r.get("stop_reason") in ("max_turns", "budget", "error",
                                    "ended_early"):
            line += " (%s)" % (stop or
                               squad_runtime.STOP_TEXT[r["stop_reason"]])
    if r.get("state_word"):
        line += "; lead: " + r["state_word"]
    return line


STALE_RUNNING = "not running (was running; pm squad ps to update)"


def lead_state(r):
    """A rollup row's squad status as text. ``pm status --squads`` never
    writes, so a lead that died while marked running still has status
    ``running``; its ``alive`` is False and this says so."""
    if r["status"] == "running" and r.get("alive") is False:
        return STALE_RUNNING
    return r["status"]


# ---------------------------------------------------------------- commands

def _with_type(ctx, rows):
    """``rows`` (squad dicts) each with its ``type``
    (:mod:`pmtool.squad_type_use`): one statement and one load of the
    types for all of them."""
    from pmtool import squad_type_use
    types = squad_type_use.for_squads(ctx.conn, ctx.project,
                                      [r["name"] for r in rows], ctx.repo)
    return [dict(r, type=types[r["name"]]) for r in rows]


def _set_type(ctx, name, type_name):
    """Check and store ``--type``; the squad's row with its ``type``."""
    from pmtool import squad_type_use
    squad_type_use.set_type(ctx.conn, ctx.project, name, type_name)
    return _with_type(ctx, [squads.get_squad(ctx.conn, ctx.project,
                                             name)])[0]


def _type_note(sq):
    t = sq.get("type") or {}
    text = "; type %s" % t.get("name") if t.get("name") else ""
    if t.get("problem"):
        text += "\n  note: %s" % t["problem"]
    return text


def cmd_squad_add(ctx, args):
    ctx.ensure_project()
    # The board's New squad dialog uses the same function (squad_create).
    from pmtool import squad_create
    writer = text_mask.cli_writer()
    sq = squad_create.create(
        ctx.conn, ctx.project, args.name, goal=args.goal or "",
        scope=args.scope or [], type_name=args.type, writer=writer,
        repo=ctx.repo, max_workers=args.max_workers,
        worker_model=args.worker_model)
    text_mask.cli_warn(writer, args.goal)
    sq = _with_type(ctx, [sq])[0]
    return sq, "added squad " + fmt_squad(sq) + _type_note(sq)


def cmd_squad_list(ctx, args):
    ctx.require_project()
    from pmtool import squad_archive
    every = squads.list_squads(ctx.conn, ctx.project)
    shown = getattr(args, "archived", False)
    hidden = sum(1 for s in every if s["archived"])
    rows = _with_type(ctx, [s for s in every if shown or not s["archived"]])
    text = "\n".join(fmt_squad(s) for s in rows) or "no squads"
    text = squad_archive.with_count(text, hidden, shown)
    return {"project": ctx.project, "squads": rows,
            "archived": squad_archive.count_info(hidden, shown)}, text


def _require_squad(ctx, name):
    sq = squads.get_squad(ctx.conn, ctx.project, name)
    if sq is None:
        raise KeyError("no squad %r in project %r" % (name, ctx.project))
    return sq


def cmd_squad_show(ctx, args):
    ctx.require_project()
    sq = _require_squad(ctx, args.name)
    tasks = [t for t in db.list_tasks(ctx.conn, ctx.project)
             if t.get("squad") == sq["name"]]
    row = next(r for r in _rollup_with_lead(ctx, archived=True)
               if not r["supervisor"] and r["name"] == sq["name"])
    out = _with_type(ctx, [sq])[0]
    out["tasks"] = tasks
    out["rollup"] = row
    text = fmt_squad_full(out) + "\n  " + fmt_rollup_row(
        row, stop_words(ctx, row))
    if tasks:
        text += "\n  tasks:\n" + "\n".join(
            "    " + cli.fmt_task(t, status=True) for t in tasks)
    return out, text


def cmd_squad_update(ctx, args):
    ctx.require_project()
    fields = {}
    for k in ("goal", "status", "max_workers", "worker_model",
              "lead_session", "lead_pid"):
        v = getattr(args, k)
        if v is not None:
            fields[k] = v
    if args.scope is not None:
        fields["scope"] = args.scope
    if args.clear_lead:
        fields["lead_session"] = None
        fields["lead_pid"] = None
    lead_model = getattr(args, "lead_model", None)
    if not fields and args.type is None and lead_model is None:
        raise ValueError("nothing to update; pass at least one field option")
    if lead_model is not None:  # refused before anything changes
        from pmtool import squad_lead_codex
        squads._require(ctx.conn, ctx.project, args.name)
        squad_lead_codex.check(ctx.conn, lead_model)
    if args.type is not None:  # refused before anything changes
        from pmtool import squad_type_use
        squad_type_use.check_settable(args.type, ctx.repo, ctx.conn,
                                              ctx.project)
        squads._require(ctx.conn, ctx.project, args.name)
    writer = text_mask.cli_writer()
    sq = squads.get_squad(ctx.conn, ctx.project, args.name)
    if fields:
        sq = squads.update_squad(ctx.conn, ctx.project, args.name,
                                 writer=writer, **fields)
        text_mask.cli_warn(writer, fields.get("goal"))
    if args.type is not None:
        sq = _set_type(ctx, sq["name"], args.type)
    else:
        sq = _with_type(ctx, [sq])[0]
    note = ""
    if lead_model is not None:
        from pmtool import squad_lead_codex as lc
        value = lc.set_lead_model(ctx.conn, ctx.project, sq["name"],
                                  lead_model)
        host = lc.host_of(ctx.conn, value or sq["worker_model"])[0]
        sq = dict(sq, lead_model=value, lead_host=host)
        note = ("\n  lead model: %s (its next launch runs on %s)"
                % (value or "none set: the worker model %s" %
                   sq["worker_model"], lc.HOST_LABELS[host]))
    return sq, "updated squad " + fmt_squad(sq) + _type_note(sq) + note


def cmd_squad_remove(ctx, args):
    ctx.require_project()
    r = squads.remove_squad(ctx.conn, ctx.project, args.name,
                            force=args.force)
    from pmtool import squad_type_use  # a new squad of that name has none
    squad_type_use.forget(ctx.conn, ctx.project, r["squad"]["name"])
    from pmtool import squad_grants  # nor its grants
    squad_grants.forget(ctx.conn, ctx.project, r["squad"]["name"])
    from pmtool import squad_lead_codex  # nor its lead model
    squad_lead_codex.forget(ctx.conn, ctx.project, r["squad"]["name"])
    text = "removed squad %s" % r["squad"]["name"]
    if r["unassigned"]:
        text += "; unassigned %s" % ", ".join(r["unassigned"])
    if r["messages"]:
        text += "; deleted its thread (%d message%s)" % (
            r["messages"], "" if r["messages"] == 1 else "s")
    return {"removed": True, "squad": r["squad"],
            "unassigned": r["unassigned"], "messages": r["messages"]}, text


def cmd_squad_assign(ctx, args):
    ctx.require_project()
    t = squads.assign(ctx.conn, ctx.project, args.slug, cli._squad_opt(args.squad))
    where = t["squad"] or squads.SUPERVISOR
    return t, "%s -> %s" % (t["slug"], where)


def cmd_squad_which(ctx, args):
    ctx.require_project()
    path = args.path
    if os.path.isabs(path):
        root = ctx.repo_root()
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root))
        if rel == ".." or rel.startswith(".." + os.sep):
            raise ValueError("path %r is outside the repo %s" % (path, root))
        path = rel
    name = squads.squad_of_path(ctx.conn, ctx.project, path)
    return ({"project": ctx.project, "path": squads._norm_path(path),
             "squad": name}, name or squads.SUPERVISOR)


def _rollup_with_lead(ctx, sprint=None, archived=False):
    """:func:`squads.rollup` rows with the board's ``liveness``, ``lead``
    and ``last_active`` (pmtool/squad_state.py) and the text's
    ``state_word``: every lead checked once (ttl 0, as every CLI
    command), the lead's state the active sprint's whatever ``sprint``
    the counts are for."""
    from pmtool import squad_state
    conn, project = ctx.conn, ctx.project
    ctx.require_project()
    with db.read_tx(conn):
        sqs = [dict(s, project=project) for s in
               squads.list_squads(conn, project)
               if archived or not s["archived"]]
        tasks = db.list_tasks(conn, project)
        checks = squads.lead_checks(sqs)
        alive = {n: c[0] for n, c in checks.items()}
        stops = squad_state.stop_reasons(project, sqs, checks, tasks)
        rows = squads.rollup(conn, project, sprint=sprint, alive=alive,
                             stops=stops, tasks=tasks, archived=archived)
        same = db.sprint_scope(conn, project, sprint) == \
            db.sprint_scope(conn, project, None)
        act = rows if same else squads.rollup(
            conn, project, alive=alive, stops=stops, tasks=tasks,
            archived=archived)
        _attach(conn, project, rows, sqs, checks, act)
    return rows


def _attach(conn, project, rows, sqs, checks, act):
    from pmtool import squad_state
    info = squad_state.lead_rows(conn, project, sqs, checks,
                                 {r["name"]: r for r in act},
                                 squad_state.questions(conn, project),
                                 spend=False)
    for r in rows:
        i = info.get(r["name"])
        if i is not None:
            r.update(liveness=i["liveness"], lead=i["lead"],
                     last_active=i["last_active"], state_word=i["word"])


def status_squads(ctx, args):
    """``pm status --squads``: one line per squad, needs-you first.
    Blocked tasks with owner ``pm`` count as escalations (to the
    supervisor), not as needs-you."""
    if getattr(args, "all", False):
        raise cli.PMError("--squads cannot be combined with --all")
    ctx.require_project()
    from pmtool import squad_archive
    name, sprint = cli._scope(ctx, args)
    shown = bool(getattr(args, "archived", False))
    rows = _rollup_with_lead(ctx, sprint=name if name is not None else "*",
                             archived=shown)
    hidden = len(squads.list_squads(ctx.conn, ctx.project, archived="only"))
    rows.sort(key=lambda r: (-r["needs_you"], r["supervisor"], r["name"]))
    head = "%s squads (%d)" % (ctx.project, len(rows) - 1)
    if hidden and not shown:
        head += ", %d archived not shown (--archived)" % hidden
    if sprint is not None:  # an agent reads the name quoted
        head += ", %s" % ref_fence.name(sprint["name"])
    lines = [head + ":"]
    lines += ["  " + fmt_rollup_row(r, stop_words(ctx, r)) for r in rows]
    return {"project": ctx.project, "order": list(cli.STATUS_ORDER),
            "sprint": cli._sprint_brief(sprint), "squads": rows,
            "archived": squad_archive.count_info(hidden, shown)}, \
        "\n".join(lines)


def register(sub):
    p = cli.add_command(sub, "squad", None, "manage squads")
    ssub = p.add_subparsers(dest="squad_cmd", metavar="COMMAND",
                            required=True)

    a = cli.add_command(ssub, "add", cmd_squad_add, "add a squad")
    a.add_argument("name")
    a.add_argument("--goal", default="")
    a.add_argument("--scope", action="extend", nargs="+", default=[],
                   metavar="GLOB",
                   help="repo-relative path glob the squad owns (repeatable)")
    a.add_argument("--max-workers", dest="max_workers", type=int,
                   metavar="N", help="workers the squad runs at once "
                                     "(default 3)")
    a.add_argument("--worker-model", dest="worker_model", metavar="NAME",
                   help="model for the squad's workers (default opus)")
    a.add_argument("--type", metavar="TYPE",
                   help="the squad's type: one of pm's built-in types or "
                        "one you accepted (default build; pm squad type "
                        "list)")

    li = cli.add_command(ssub, "list", cmd_squad_list, "list squads")
    li.add_argument("--archived", action="store_true",
                    help="also archived squads (left out by default)")

    s = cli.add_command(ssub, "show", cmd_squad_show,
                        "show a squad, its tasks and counts")
    s.add_argument("name")

    u = cli.add_command(ssub, "update", cmd_squad_update, "edit squad fields")
    u.add_argument("name")
    u.add_argument("--goal")
    u.add_argument("--scope", nargs="*", metavar="GLOB",
                   help="replace the scope (no globs clears it)")
    u.add_argument("--status", choices=squads.SQUAD_STATUSES)
    u.add_argument("--max-workers", dest="max_workers", type=int,
                   metavar="N")
    u.add_argument("--worker-model", dest="worker_model", metavar="NAME")
    u.add_argument("--lead-model", dest="lead_model", metavar="NAME|-",
                   help="the model the lead runs on at its next launch (a "
                        "model on the codex runner runs it as a headless "
                        "codex exec session); - clears it (the lead runs "
                        "on --worker-model)")
    u.add_argument("--type", metavar="TYPE",
                   help="the squad's type: one of pm's built-in types or "
                        "one you accepted (pm squad type list)")
    u.add_argument("--lead-session", dest="lead_session", metavar="ID")
    u.add_argument("--lead-pid", dest="lead_pid", type=int, metavar="PID")
    u.add_argument("--clear-lead", dest="clear_lead", action="store_true",
                   help="clear lead_session and lead_pid")

    r = cli.add_command(ssub, "remove", cmd_squad_remove, "delete a squad")
    r.add_argument("name")
    r.add_argument("--force", action="store_true",
                   help="also when it has open tasks (they are unassigned)")

    g = cli.add_command(ssub, "assign", cmd_squad_assign,
                        "put a task in a squad (- for the supervisor)")
    g.add_argument("slug")
    g.add_argument("squad", metavar="NAME|-")

    w = cli.add_command(ssub, "which", cmd_squad_which,
                        "which squad owns a path")
    w.add_argument("path")

    squad_runtime.register(ssub)
    squad_merge.register(ssub)
    from pmtool import squad_messages_cmd
    squad_messages_cmd.register(ssub)
    from pmtool import squad_reach
    squad_reach.register(ssub)
