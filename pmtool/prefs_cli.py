"""``pm prefs get|set|unset``: read and write board preferences.

See :mod:`pmtool.prefs` for how prefs are stored. Without ``--global`` a
command acts on the current project's prefs (``get`` shows the merged
view: global, overridden by the project's).
"""

import json

from pmtool import cli, gitops, prefs, themes

# The theme pick (docs/design/themes.md): only a listed theme's id.
THEME_NAME_PREF = "board.theme-name"


def _scope(ctx, args):
    if args.global_:
        return "global", None
    return "project", ctx.project


def _fmt(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _parse_value(raw):
    """VALUE as JSON (``true``, ``3``, ``"x"``, ``[1]``); text that isn't
    valid JSON is taken as a string."""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def cmd_prefs_get(ctx, args):
    if args.global_:
        view = prefs.prefs_view(ctx.conn, None)
    else:
        view = prefs.prefs_view(ctx.conn, ctx.project)
    if args.key is not None:
        prefs.check_key(args.key)
        value = view["prefs"].get(args.key)
        source = ("project" if args.key in view["overrides"] else
                  "global" if args.key in view["global"] else None)
        data = {"project": view["project"], "key": args.key,
                "value": value, "source": source}
        return data, ("%s (unset)" % args.key if source is None
                      else "%s = %s  (%s)" % (args.key, _fmt(value), source))
    lines = []
    for k in sorted(view["prefs"]):
        src = "project" if k in view["overrides"] else "global"
        lines.append("%s = %s  (%s)" % (k, _fmt(view["prefs"][k]), src))
    return view, "\n".join(lines) or "no prefs set"


def _writable(ctx, key):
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
    scope_flag(g)

    s = cli.add_command(psub, "set", cmd_prefs_set,
                        "set a pref (VALUE is JSON; other text is a string)")
    s.add_argument("key")
    s.add_argument("value")
    scope_flag(s)

    u = cli.add_command(psub, "unset", cmd_prefs_unset, "delete a pref")
    u.add_argument("key")
    scope_flag(u)
