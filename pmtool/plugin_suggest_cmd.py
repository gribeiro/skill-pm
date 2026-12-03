"""``pm insights plugins [--all]``: work the project keeps repeating that a
plugin could take over, found by :mod:`pmtool.plugin_suggest` (no model;
``docs/spikes/plugin-suggestions.md``). ``--json`` is the payload of ``GET
/api/plugin-suggestions/<project>``. Read-only and open to everyone.

``pm insights plugins answer ID create|later|never|undo [--dry-run]``:
the user's answer (:mod:`pmtool.plugin_suggest_answers`); an agent, the
PM included, is refused (exit 2).

Mounted under ``pm insights`` by :func:`pmtool.insights_store_cmd.add_to`
(which owns that command's subcommands); not a ``*_cli`` module, whose
``register`` would add a top-level command."""

from pmtool import cli


def cmd_plugins(ctx, args):
    ctx.require_project()
    from pmtool import plugin_suggest
    data = plugin_suggest.suggest(ctx.conn, ctx.project, all=args.all,
                                  repo=_repo_root(ctx))
    return data, plugin_suggest.fmt_text(data)


def _repo_root(ctx):
    from pmtool import gitops
    try:
        return gitops.repo_root(ctx.repo)
    except Exception:  # noqa: BLE001 - not in a repository: none
        return None


def cmd_answer(ctx, args):
    ctx.require_project()
    from pmtool import plugin_suggest_answers as psa, text_mask
    by = psa.check_caller(ctx.conn, ctx.project)
    out = psa.answer(ctx.conn, ctx.project, args.id, args.answer, by,
                     dry_run=args.dry_run, repo=_repo_root(ctx),
                     writer=text_mask.cli_writer())
    out.pop("status", None)
    return out, psa.fmt_text(out, args.answer)


def add_to(sub):
    """Add ``plugins`` under ``pm insights``."""
    p = cli.add_command(sub, "plugins", cmd_plugins,
                        "work this project keeps repeating that a plugin "
                        "could take over, counted from its history (no "
                        "model; read-only)")
    p.add_argument("--all", action="store_true",
                   help="also list the suggestions already answered, with "
                        "their answer")
    a = p.add_subparsers(dest="plugins_cmd", metavar="COMMAND")
    q = cli.add_command(a, "answer", cmd_answer,
                        "answer a plugin suggestion (yours only: an agent "
                        "is refused): create files a task for the PM to "
                        "build it, disabled; later hides it for 5 sprints "
                        "or until it is counted half as often again; never "
                        "hides it for good; undo takes the answer back")
    q.add_argument("id", help="the suggestion's id (pm insights plugins)")
    q.add_argument("answer", choices=("create", "later", "never", "undo"))
    q.add_argument("--dry-run", action="store_true",
                   help="print the task or convention page create would "
                        "make, and write nothing")
