"""``pm insights plugins [--all]``: work the project keeps repeating that a
plugin could take over, found by :mod:`pmtool.plugin_suggest` (no model;
``docs/spikes/plugin-suggestions.md``). ``--json`` is the payload of ``GET
/api/plugin-suggestions/<project>``. Read-only and open to everyone.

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


def add_to(sub):
    """Add ``plugins`` under ``pm insights``."""
    p = cli.add_command(sub, "plugins", cmd_plugins,
                        "work this project keeps repeating that a plugin "
                        "could take over, counted from its history (no "
                        "model; read-only)")
    p.add_argument("--all", action="store_true",
                   help="also list the suggestions already answered, with "
                        "their answer")
