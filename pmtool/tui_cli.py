"""Open the user's terminal app."""

from pmtool import cli


def cmd_tui(ctx, args):
    import sys

    from pmtool import plugin_trust

    why = plugin_trust.agent_problem()
    if why:
        raise cli.PMError("Only the user can run pm tui (%s)." % why)
    if sys.platform == "win32":
        raise cli.PMError("pm tui is unavailable on Windows because its "
                          "Python standard library has no curses module.")
    if not all(is_tty for _, is_tty in plugin_trust.terminals()):
        raise cli.PMError("pm tui needs an interactive terminal, so use pm status.")
    try:
        import curses
    except ImportError:
        raise cli.PMError("pm tui needs Python's curses module.") from None

    from pmtool import tui_model, tui_terminal

    ctx.require_project()
    try:
        tui_terminal.run(ctx.conn, tui_model.State(ctx.project, repo_hint=ctx.repo))
    except KeyboardInterrupt:
        ctx.exit_code = 130
    except curses.error:
        raise cli.PMError("pm tui could not use this terminal.") from None
    return None, ""


def register(subparsers):
    cli.add_command(subparsers, "tui", cmd_tui,
                    "open the terminal app (only you)")
