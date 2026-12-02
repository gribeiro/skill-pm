"""``pm prefs get|list|set|unset``: read and write board preferences.

See :mod:`pmtool.prefs` for how prefs are stored. Without ``--global`` a
command acts on the current project's prefs (``get`` shows the merged
view: global, overridden by the project's).
"""

import json

from pmtool import cli, gitops, prefs, ref_fence, themes

# The theme pick (docs/design/themes.md): only a listed theme's id.
THEME_NAME_PREF = "board.theme-name"


def _scope(ctx, args):
    if args.global_:
        return "global", None
    return "project", ctx.project


def _fmt(value):
    """The value as JSON; an agent reads a text value quoted (whoever set
    it), and anything else as one word or quoted (pmtool/ref_fence.py)."""
    if ref_fence.for_user():
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    if isinstance(value, str):
        return ref_fence.quote(value, 200, user=False)
    return ref_fence.ident(json.dumps(value, sort_keys=True,
                                      ensure_ascii=True), user=False)


def _parse_value(raw):
    """VALUE as JSON (``true``, ``3``, ``"x"``, ``[1]``); text that isn't
    valid JSON is taken as a string."""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def cmd_prefs_get(ctx, args):
    # One named key is always shown; the full list leaves pm's internal
    # keys (launch claims) out unless --all.
    key = getattr(args, "key", None)  # `pm prefs list` has none
    every = bool(args.all or key is not None)
    if args.global_:
        view = prefs.prefs_view(ctx.conn, None, include_internal=every)
    else:
        view = prefs.prefs_view(ctx.conn, ctx.project,
                                include_internal=every)
    if key is not None:
        prefs.check_key(key)
        value = view["prefs"].get(key)
        source = ("project" if key in view["overrides"] else
                  "global" if key in view["global"] else None)
        data = {"project": view["project"], "key": key,
                "value": value, "source": source}
        text = ("%s (unset)" % key if source is None
                else "%s = %s  (%s)" % (key, _fmt(value), source))
        gone = _theme_gone(key, value, source)
        if gone:
            data["shown"] = gone[0]
            text += "\n" + gone[1]
        return data, text
    lines = []
    for k in sorted(view["prefs"]):
        src = "project" if k in view["overrides"] else "global"
        lines.append("%s = %s  (%s)" % (k, _fmt(view["prefs"][k]), src))
    return view, "\n".join(lines) or "no prefs set"


def _theme_gone(key, value, source):
    """For a ``board.theme-name`` that is no longer a listed theme: what
    the board shows instead (a project's pick gives way to the board's
    theme, the board's to the default) and a line saying so; else None."""
    if key != THEME_NAME_PREF or source is None:
        return None
    try:
        themes.check_choice(value)
        return None
    except ValueError:
        pass
    if source == "project":
        return ("board", "not a theme any more: the board shows this project "
                "in the board's theme (pm prefs unset %s clears it)" % key)
    return ("default", "not a theme any more: the board shows the default "
            "theme")


# Prefs that decide who is the PM (pmtool.hosts) and pm's own launch
# claims (pmtool.launch_claim): an agent never writes them with `pm prefs`.
AGENT_REFUSED = {
    "hosts.": "%s chooses the project's PM, which is the user's choice: "
              "ask the user to set it with `pm pm set` in a terminal, or on "
              "the board (Settings > Project > Preferred PM)",
    "launch.": "%s is a launch claim pm writes while it starts a squad lead "
               "or a worker (one launch at a time); agents don't change it. "
               "If a launch looks stuck, a launch's refusal and `pm "
               "recover` name the process that holds it and, once it has "
               "held it too long, how to stop it",
}


def _agent_refusal(key):
    """The refusal text for an agent writing ``key``, or None."""
    for prefix, text in AGENT_REFUSED.items():
        if key.startswith(prefix):
            from pmtool import hosts
            if hosts.detect()["role"] != "user":
                return text % key
    return None


def _writable(ctx, key):
    refused = _agent_refusal(key)
    if refused:
        raise cli.PMError(refused)
    try:
        root = gitops.repo_root(ctx.repo)
    except (cli.PMError, gitops.GitError, OSError):
        root = None
    try:
        return prefs.check_writable(key, root)
    except PermissionError as e:
        raise cli.PMError(str(e))


def cmd_prefs_set(ctx, args):
    _writable(ctx, args.key)
    scope, project = _scope(ctx, args)
    value = _parse_value(args.value)
    if value is None:
        raise ValueError("null is not a pref value; use pm prefs unset")
    if args.key == THEME_NAME_PREF:
        themes.check_choice(value)
    stored = prefs.set_pref(ctx.conn, scope, args.key, value, project)
    return ({"scope": scope, "project": project, "key": args.key,
             "value": stored},
            "%s = %s  (%s)" % (args.key, _fmt(stored), scope))


def cmd_prefs_unset(ctx, args):
    _writable(ctx, args.key)
    scope, project = _scope(ctx, args)
    removed = prefs.unset_pref(ctx.conn, scope, args.key, project)
    return ({"scope": scope, "project": project, "key": args.key,
             "removed": removed},
            "%s %s (%s)" % ("unset" if removed else "was not set:",
                            args.key, scope))


def register(subparsers):
    p = cli.add_command(subparsers, "prefs", None, "board preferences")
    psub = p.add_subparsers(dest="prefs_cmd", metavar="COMMAND",
                            required=True)

    def scope_flag(sp):
        sp.add_argument("--global", dest="global_", action="store_true",
                        help="global prefs instead of the project's")

    g = cli.add_command(psub, "get", cmd_prefs_get,
                        "show prefs (merged: global, then the project's)")
    g.add_argument("key", nargs="?", help="one key (default: all)")
    g.add_argument("--all", action="store_true",
                   help="also pm's internal keys (launch.*: launch claims)")
    scope_flag(g)

    ls = cli.add_command(psub, "list", cmd_prefs_get,
                         "list the prefs (merged: global, then the "
                         "project's), like `pm prefs get` with no key")
    ls.add_argument("--all", action="store_true",
                    help="also pm's internal keys (launch.*: launch claims)")
    scope_flag(ls)

    s = cli.add_command(psub, "set", cmd_prefs_set,
                        "set a pref (VALUE is JSON; other text is a string)")
    s.add_argument("key")
    s.add_argument("value")
    scope_flag(s)

    u = cli.add_command(psub, "unset", cmd_prefs_unset, "delete a pref")
    u.add_argument("key")
    scope_flag(u)
