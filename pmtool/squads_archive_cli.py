"""``pm squad archive NAME [--yes]`` and ``pm squad restore NAME``
(:mod:`pmtool.squad_archive`; README_AGENTS.md, "Archiving a squad").

Named ``squads_...`` so it sorts after ``squad_cli``, which adds the
``pm squad`` group these commands join (``cli.plugins()`` imports the
``*_cli`` modules in name order)."""

from pmtool import cli, squad_archive as sa


def _repo(ctx):
    """A checkout of the project; False in a plain folder that is the
    project's own (its name, no --project) when pm knows no checkout
    either: there is no repository, so no squad branch to check
    (docs/plain-folders.md); None when pm can't tell."""
    try:
        return ctx.repo_root()
    except Exception:  # noqa: BLE001 - not in a checkout: found from events
        from pmtool import gitlinks
        try:
            found = gitlinks.repo_for(ctx.conn, ctx.project, None)
        except Exception:  # noqa: BLE001 - the guard says it couldn't check
            found = None
        if found is None and ctx.project_from_folder:
            return False
        return found


def cmd_archive(ctx, args):
    ctx.require_project()
    out = sa.archive(ctx.conn, ctx.project, args.name, yes=args.yes,
                     repo=_repo(ctx))
    name = out["squad"]["name"]
    lines = ["archived squad %s" % name]
    if out["stopped"]:
        lines.append("stopped its lead (pid %s, %s)" % (
            out["stopped"].get("pid"),
            " then ".join(out["stopped"].get("signals") or []) or
            "it had exited"))
    rest = [i for i in out["open"] if i["kind"] != "lead_running"]
    if rest:
        lines.append("still open, recorded on the archive event:")
        lines += ["  - " + i["text"] for i in rest]
    lines.append("its tasks, runs, logs and thread stay readable (pm squad "
                 "show %s); pm squad restore %s brings it back" % (name,
                                                                  name))
    return out, "\n".join(lines)


def cmd_restore(ctx, args):
    ctx.require_project()
    out = sa.restore(ctx.conn, ctx.project, args.name)
    name = out["squad"]["name"]
    lines = ["restored squad %s: listed again and owns its scope again; "
             "nothing was launched (pm squad launch %s)" % (name, name)]
    lines += sa.overlap_text(out["overlaps"])
    return out, "\n".join(lines)


def register(subparsers):
    ssub = cli.subcommands(subparsers, "squad")
    a = cli.add_command(ssub, "archive", cmd_archive,
                        "archive a squad: hidden from the lists, history "
                        "kept (you or the PM)")
    a.add_argument("name")
    a.add_argument("--yes", action="store_true",
                   help="archive it even with work still open (a running "
                        "lead is stopped first)")
    r = cli.add_command(ssub, "restore", cmd_restore,
                        "bring an archived squad back (you or the PM)")
    r.add_argument("name")
