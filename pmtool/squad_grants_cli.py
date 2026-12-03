"""``pm squad type accept NAME [--withdraw]`` and ``pm squad grant SQUAD
TOOL [--revoke]``: what only the user decides about squad types
(:mod:`pmtool.squad_grants`; docs/squad-types.md).

``accept`` prints the whole type file as pm read it (fenced for an agent
reader, as ``pm squad type show`` does), with where it comes from, its
path and digest, and records the user's acceptance of exactly that digest
for the project: the bytes shown are the bytes digested. ``--digest D``
refuses when the file's digest isn't ``D`` (the file changed after you
read it). ``--withdraw`` drops the acceptance.

``grant`` records that the user allows squad SQUAD a tool its type asks
for (``web``); ``--revoke`` takes it back.

Who may run them: only the user, checked exactly as ``pm plugin add|
enable`` and ``disable|remove`` are (:mod:`pmtool.plugin_trust`):
accepting and granting need :func:`~pmtool.plugin_trust.trust_problem`
to find nothing (no agent marker, no ``PM_AGENT``, and a terminal, or
``PM_PLUGIN_TRUST=1`` on a database that isn't the real one);
withdrawing and revoking need :func:`~pmtool.plugin_trust.agent_problem`
to find nothing (no terminal needed, as for ``pm plugin disable``)."""

from pmtool import cli


def _user_only(command, why, how):
    raise cli.PMError(
        "`pm %s` is the user's decision: %s, so only you can do it (%s). "
        "Run `%s` yourself in a terminal" % (command, how, why,
                                            "pm " + command))


def trust_check(command, how):
    """PMError unless the user (not an agent) runs ``command`` at a
    terminal (``pmtool.plugin_trust.trust_problem``)."""
    from pmtool import plugin_trust
    why = plugin_trust.trust_problem()
    if why:
        _user_only(command, why, how)


def user_check(command, how):
    """PMError when an agent runs ``command``
    (``pmtool.plugin_trust.agent_problem``)."""
    from pmtool import plugin_trust
    why = plugin_trust.agent_problem()
    if why:
        _user_only(command, why, how)


ACCEPT_HOW = ("a squad type's text is instructions every lead and worker of "
              "its squads follow")
GRANT_HOW = "a grant lets a squad's lead use tools beyond pm's own list"


# ---------------------------------------------------------------- accept

def cmd_type_accept(ctx, args):
    from pmtool import ref_fence, squad_grants, squad_type_use
    from pmtool import squad_types as st
    ctx.require_project()
    name = args.name
    command = "squad type accept %s%s" % (
        name if st.NAME_RE.match(name or "") else "NAME",
        " --withdraw" if args.withdraw else "")
    if args.withdraw:
        user_check(command, ACCEPT_HOW)
    else:
        trust_check(command, ACCEPT_HOW)
    if not st.NAME_RE.match(name or ""):
        raise ValueError("%s is not a squad type's name (pm squad type list)"
                         % ref_fence.named(name))
    before = squad_type_use.read(ctx.conn, ctx.project)["accepted"].get(name)
    if args.withdraw:
        if before is None:
            raise ValueError("you haven't accepted squad type %s in project "
                             "%s: nothing to withdraw" % (name, ctx.project))
        squad_grants.withdraw(ctx.conn, ctx.project, name, before)
        return ({"type": name, "project": ctx.project, "withdrawn": True,
                 "digest": before.get("digest")},
                "withdrew your acceptance of squad type %s (digest %s) in "
                "project %s: a squad of that type won't launch until you "
                "accept it again" % (name, before.get("digest"),
                                     ctx.project))
    if name == squad_type_use.DEFAULT:
        raise ValueError("pm always uses its own build for a squad of type "
                         "build, whatever file is named build.md: give your "
                         "file another name (pm squad type new NAME --from "
                         "build), edit it, and accept that name")
    t = st.get(name, ctx.repo)  # KeyError, SquadTypeError: refused
    if t["built_in"]:
        raise ValueError("squad type %s is pm's built-in type: it ships with "
                         "pm and needs no acceptance" % name)
    if args.digest and args.digest != t["digest"]:
        from pmtool import usage_mask  # digests stay readable in an error
        usage_mask.own(t["digest"])
        usage_mask.own(args.digest)
        raise ValueError("the file of squad type %s changed: its digest is "
                         "%s, not %s; nothing was accepted. Read it again "
                         "with `pm squad type show %s`" % (
                             name, t["digest"], args.digest, name))
    again = before is not None and before.get("digest") == t["digest"]
    rec = before if again else squad_grants.accept(ctx.conn, ctx.project,
                                                   t, before)
    from pmtool import squad_types_cli  # the file as show prints it
    out, shown = squad_types_cli.cmd_type_show_of(t, {name: rec})
    out = dict(out, project=ctx.project, accepted=True,
               previous=(before or {}).get("digest"))
    if again:
        line = ("you had already accepted this version of squad type %s "
                "(digest %s) in project %s" % (name, t["digest"],
                                               ctx.project))
    elif before is not None:
        line = ("accepted squad type %s, digest %s, from %s, in project %s "
                "(it replaces the version you accepted before, digest %s)"
                % (name, t["digest"], t["origin"], ctx.project,
                   before.get("digest")))
    else:
        line = ("accepted squad type %s, digest %s, from %s, in project %s"
                % (name, t["digest"], t["origin"], ctx.project))
    line += (". A changed file needs your acceptance again; `pm squad type "
             "accept %s --withdraw` takes it back." % name)
    return out, shown + "\n\n" + line


# ---------------------------------------------------------------- grant

def cmd_grant(ctx, args):
    from pmtool import squad_grants, squad_type_use, squads
    ctx.require_project()
    import re
    shown = args.name if re.match(r"^[a-z0-9][a-z0-9-]{0,47}$",
                                  args.name or "") else "SQUAD"
    command = "squad grant %s %s%s" % (shown, args.tool,
                                       " --revoke" if args.revoke else "")
    if args.revoke:
        user_check(command, GRANT_HOW)
    else:
        trust_check(command, GRANT_HOW)
    sq = squads.get_squad(ctx.conn, ctx.project, args.name)
    if sq is None:
        raise KeyError("no squad %r in project %r" % (args.name,
                                                       ctx.project))
    granted = squad_type_use.read(ctx.conn, ctx.project)["grants"].get(
        sq["name"], [])
    tool = args.tool
    if args.revoke:
        if tool not in granted:
            raise ValueError("squad %s has no %s grant to revoke"
                             % (sq["name"], tool))
        now = [g for g in granted if g != tool]
        squad_grants.set_grants(ctx.conn, ctx.project, sq["name"], now,
                                "squad_revoke", tool)
    else:
        now = sorted(set(granted) | {tool})
        if now != granted:
            squad_grants.set_grants(ctx.conn, ctx.project, sq["name"], now,
                                    "squad_grant", tool)
    try:
        repo = ctx.repo_root()
    except Exception:  # noqa: BLE001 - no repository: pm's and the user's
        repo = None
    summ, _ = squad_type_use.of_squad(ctx.conn, ctx.project, sq["name"],
                                      repo)
    g = summ["grants"]
    out = {"squad": sq["name"], "tool": tool, "revoked": bool(args.revoke),
           "granted": g["granted"], "type": summ["name"],
           "needed": g["needed"], "missing": g["missing"], "adds": g["adds"]}
    adds = ", ".join(squad_grants.TOOLS[tool])
    if args.revoke:
        text = ("revoked %s access (%s) for squad %s" % (tool, adds,
                                                         sq["name"]))
        if tool in g["needed"]:
            text += ("; its type %s asks for it, so its lead won't launch "
                     "or resume until you grant it again" % summ["name"])
    else:
        text = "granted %s access (%s) to squad %s" % (tool, adds,
                                                       sq["name"])
        if tool in g["needed"]:
            text += ("; its lead's launch and resume add %s to its tools"
                     % adds)
        else:
            text += ("; its type %s doesn't ask for it, so this adds nothing "
                     "to its launch until the squad has a type that does"
                     % summ["name"])
    return out, text


def register_type(sub):
    """``pm squad type accept``, added to ``pm squad type``'s subcommands
    (``pmtool.squad_types_cli.register``)."""
    a = cli.add_command(sub, "accept", cmd_type_accept,
                        "accept a squad type that isn't built in: prints its "
                        "whole file and records its digest (only you)")
    a.add_argument("name")
    a.add_argument("--digest", metavar="SHA256",
                   help="refuse unless the file's digest is this one (the "
                        "one you read with pm squad type show)")
    a.add_argument("--withdraw", action="store_true",
                   help="take your acceptance back")


def register(subparsers):
    from pmtool import squad_grants
    ssub = cli.subcommands(subparsers, "squad")
    g = cli.add_command(ssub, "grant", cmd_grant,
                        "allow a squad a tool its type asks for, such as web "
                        "access (only you)")
    g.add_argument("name", metavar="SQUAD")
    g.add_argument("tool", choices=sorted(squad_grants.TOOLS))
    g.add_argument("--revoke", action="store_true",
                   help="take the grant back")
