"""``pm host list`` and ``pm pm claim|status|release|set``: the connected
host sessions and the PM role (``pmtool/hosts.py``, ``docs/hosts.md``)."""

from pmtool import cli, db, hosts


def _role_text(st):
    lines = [hosts.fmt_line(st)]
    you = st["you"]
    if you["role"] == "host":
        lines.append("this session: %s%s" % (
            hosts.label(you["host"], you["session"]) if you["session"] else
            "%s (no session id: it can't be the PM)" %
            hosts.LABELS[you["host"]],
            ", the PM" if you["is_pm"] else ", not the PM"))
    elif you["role"] == "user":
        lines.append("this is you (no agent marker): never refused")
    elif you["role"] == "subagent":
        lines.append("this session: a sub-agent of %s (%s): it acts for "
                     "that session" % (hosts.label(you["parent"]["host"],
                                                   you["parent"]["session"]),
                                       hosts.why_sub(you["parent"])))
    else:
        lines.append("this is %s: it acts for the PM that started it"
                     % {"lead": "a squad lead", "worker": "a pm worker run",
                        "assistant": "the request assistant",
                        "owner": "the product owner run",
                        "analyst": "the Insights analyst run",
                        "drafter": "the saved job drafting assistant"}[
                            you["role"]])
    if you.get("parent_error"):
        lines.append("%s is ignored: %s" % (hosts.PARENT_ENV,
                                            you["parent_error"]))
    lines.append("windows: connected %d min, PM replaceable after %d min "
                 "without a command" % (st["connected_minutes"],
                                        st["pm_stale_minutes"]))
    if not st.get("active", True):
        lines.append("hosts are off for this database (a test or temp "
                     "database; PM_HOSTS=1 turns them on)")
    return lines


def cmd_pm_status(ctx, args):
    ctx.require_project()
    st = hosts.status(ctx.conn, ctx.project)
    st["active"] = hosts.active()
    lines = _role_text(st)
    for s in st["connected"]:
        lines.extend(_session_lines(s, "  "))
    return st, "\n".join(lines)


def _session_lines(s, indent=""):
    """A session's line and, under it, its sub-agents'."""
    out = ["%s%s%s  last seen %s%s" % (
        indent, hosts.label(s["host"], s["session"]),
        "  (PM)" if s["is_pm"] else "", hosts.ago(s["last_seen"]),
        "" if s["connected"] else "  (not connected)")]
    for c in s.get("subagents") or []:
        out.append("%s  sub-agent %s  last seen %s%s" % (
            indent, hosts.short(c["session"]), hosts.ago(c["last_seen"]),
            "" if c["connected"] else "  (not connected)"))
    return out


def cmd_pm_claim(ctx, args):
    actor = hosts.detect_in(ctx.conn, ctx.project)
    if actor["role"] != "user" and \
            db.get_project(ctx.conn, ctx.project) is None:
        # A new repo: there is nothing to be the PM of yet. Not an error,
        # so the skill's orient step reads it like any other answer; the
        # claim after `pm project set` (or the first PM-only command)
        # makes it.
        return ({"won": None, "how": "no-project", "project": ctx.project,
                 "pm": None, "replaced": None, "reason": None},
                "no project %s yet: nothing to claim; claim again after "
                "`pm project set`" % ctx.project)
    ctx.require_project()
    if actor["role"] == "user":
        raise cli.PMError(
            "the PM role belongs to an agent session: run `pm pm claim` "
            "from the Claude Code, Codex or Antigravity session that should"
            " be the PM. You choose which host it is with `pm pm set "
            "--preferred KIND` or the board's Settings > Project")
    if actor["role"] == "subagent":
        p = actor["parent"]
        return ({"won": None, "acts_for_pm": True, "role": "subagent",
                 "parent": p, "project": ctx.project},
                "this session is a sub-agent of %s (%s): it acts for that "
                "session and never claims the role; carry on" % (
                    hosts.label(p["host"], p["session"]), hosts.why_sub(p)))
    if actor["role"] != "host":
        # A squad lead following the orient step: nothing to claim.
        return ({"won": None, "acts_for_pm": True, "role": actor["role"],
                 "project": ctx.project},
                "this process was started by pm for the PM (%s): it acts "
                "for the PM and never claims the role; carry on" %
                actor["role"])
    res = hosts.claim(ctx.conn, ctx.project, actor, force=args.force)
    res["project"] = ctx.project
    if not res["won"]:
        ctx.exit_code = 1
        hosts.shorten(res)  # a refused session isn't the PM: no full id
        return res, (
            "not the PM: %s. Work as a worker or observer, or tell the user"
            " (they choose the PM: Settings > Project > Preferred PM, or "
            "`pm pm release` in a terminal)" % res["reason"])
    if res["how"] == "held":
        return res, "this session is already the PM of %s" % ctx.project
    text = "this session is now the PM of %s (%s)" % (
        ctx.project, hosts._HOW.get(res["how"], res["how"]))
    if res["replaced"]:
        text += "; %s is no longer the PM" % hosts.label(
            res["replaced"]["host"], res["replaced"]["session"])
    return res, text


def cmd_pm_release(ctx, args):
    ctx.require_project()
    res = hosts.release(ctx.conn, ctx.project,
                        hosts.detect_in(ctx.conn, ctx.project),
                        force=args.force)
    res["project"] = ctx.project
    if not res["released"]:
        return res, "%s has no PM" % ctx.project
    return res, "released: %s is no longer the PM of %s" % (
        hosts.label(res["pm"]["host"], res["pm"]["session"]), ctx.project)


def cmd_pm_set(ctx, args):
    ctx.require_project()
    if hosts.detect()["role"] != "user":
        raise cli.PMError(
            "only the user chooses the PM: ask them to set it on the board "
            "(Settings > Project > Preferred PM) or with `pm pm set` in a "
            "terminal")
    if args.preferred is None and args.connected_minutes is None and \
            args.stale_minutes is None:
        cfg = hosts.settings(ctx.conn, ctx.project)
    else:
        cfg = hosts.set_settings(ctx.conn, ctx.project,
                                 preferred=args.preferred,
                                 connected_minutes=args.connected_minutes,
                                 pm_stale_minutes=args.stale_minutes)
    return dict(cfg, project=ctx.project), (
        "preferred PM: %s; connected window %d min; a PM is replaceable "
        "after %d min without a command" % (
            hosts.LABELS[cfg["preferred"]], cfg["connected_minutes"],
            cfg["pm_stale_minutes"]))


def cmd_host_list(ctx, args):
    ctx.require_project()
    rows = hosts.list_sessions(ctx.conn, ctx.project,
                               include_stale=args.all)
    cfg = hosts.settings(ctx.conn, ctx.project)
    data = {"project": ctx.project, "sessions": rows,
            "connected_minutes": cfg["connected_minutes"],
            "active": hosts.active()}
    you = hosts.whoami(hosts.get_role(ctx.conn, ctx.project),
                       hosts.detect_in(ctx.conn, ctx.project))
    if not hosts.sees_full_ids(you):
        hosts.shorten(data)
        rows = data["sessions"]
    if not rows:
        return data, "no host sessions %s in %s" % (
            "recorded" if args.all else
            "seen in the last %d min" % cfg["connected_minutes"],
            ctx.project)
    return data, "\n".join(line for r in rows
                           for line in _session_lines(r))


def register(sub):
    p = cli.add_command(sub, "pm", None,
                        "the PM role: which host session is the PM")
    psub = p.add_subparsers(dest="pm_cmd", metavar="SUBCOMMAND",
                            required=True)
    cli.add_command(psub, "status", cmd_pm_status,
                    "who is the PM, the preferred host and who is "
                    "connected")
    c = cli.add_command(psub, "claim", cmd_pm_claim,
                        "make this host session the PM (exit 1 when "
                        "refused)")
    c.add_argument("--force", action="store_true",
                   help="take it from a PM that is still active (only when "
                        "the user says so; logged)")
    r = cli.add_command(psub, "release", cmd_pm_release,
                        "give up the PM role (the user: whoever holds it)")
    r.add_argument("--force", action="store_true",
                   help="release another session's role (a host session, "
                        "only when the user says so; logged; refused for "
                        "sub-agents and pm's own agents)")
    s = cli.add_command(psub, "set", cmd_pm_set,
                        "the user's PM settings for this project")
    s.add_argument("--preferred", choices=hosts.PREFERRED,
                   help="the host that should be the PM (any: the first "
                        "connected host)")
    s.add_argument("--connected-minutes", type=int, metavar="N",
                   help="a host is connected while it ran a pm command in "
                        "the last N minutes (default %d)"
                        % hosts.CONNECTED_MINUTES)
    s.add_argument("--stale-minutes", type=int, metavar="N",
                   help="a PM that ran no pm command for N minutes can be "
                        "replaced by the next claim (default %d)"
                        % hosts.PM_STALE_MINUTES)
    h = cli.add_command(sub, "host", None, "connected host sessions")
    hsub = h.add_subparsers(dest="host_cmd", metavar="SUBCOMMAND",
                            required=True)
    hl = cli.add_command(hsub, "list", cmd_host_list,
                         "host sessions that ran pm in this project lately")
    hl.add_argument("--all", action="store_true",
                    help="also those not connected any more (kept %d h)"
                         % hosts.EXPIRE_HOURS)
