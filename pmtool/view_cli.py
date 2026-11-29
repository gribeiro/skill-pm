"""``pm view``: the board's saved views of a project.

Views are saved on the board (Views menu, "Save current view...") and
stored by :mod:`pmtool.views`; the CLI lists, shows and deletes them, and
``pm view add NAME --definition JSON`` saves one from a script (keys:
``views.VIEW_KEYS``, e.g. ``{"owner": ["you"], "pri": ["P0"]}``). A view
is named by its name or its id. The built-in views (All tasks, Needs me,
Running now, Recently done) are part of the board, not stored, so they are
not listed here. Standard library only.
"""

import json

from pmtool import cli, ref_fence, views

N = ref_fence.name  # an agent reads names and search text quoted


def _find(ctx, ref):
    """The view named ``ref`` (or with id ``ref``), or KeyError."""
    v = views.find_view(ctx.conn, ctx.project, " ".join(str(ref).split()))
    if v is None and str(ref).strip().lstrip("#").isdigit():
        try:
            v = views.get_view(ctx.conn, ctx.project,
                               int(str(ref).strip().lstrip("#")))
        except KeyError:
            v = None
    if v is None:
        raise KeyError("no view %r in project %r (pm view list shows them)"
                       % (ref, ctx.project))
    return v


def _summary(d):
    parts = []
    for k in views.VIEW_KEYS:
        if k not in d:
            continue
        v = d[k]
        if k == "display":
            v = ", ".join("%s=%s" % (x, v[x]) for x in sorted(v)
                          if x not in ("v", "fields"))
        elif isinstance(v, list):
            v = ",".join(v)
        elif v is None:
            v = "none"
        parts.append("%s: %s" % (k, json.dumps(v) if v == "" else N(v)))
    return "; ".join(parts) or "(no filters)"


def cmd_list(ctx, args):
    ctx.require_project()
    rows = views.list_views(ctx.conn, ctx.project)
    favs = {f["ref"] for f in views.list_favourites(ctx.conn, ctx.project)
            if f["kind"] == "view"}
    for v in rows:
        v["favourite"] = str(v["id"]) in favs
    text = "\n".join("%-4s %s%s\n     %s" % (
        "#%d" % v["id"], N(v["name"]), "  *" if v["favourite"] else "",
        _summary(v["definition"])) for v in rows) or "no saved views"
    return {"project": ctx.project, "views": rows}, text


def cmd_show(ctx, args):
    ctx.require_project()
    v = _find(ctx, args.name)
    v["favourite"] = views.is_favourite(ctx.conn, ctx.project, "view",
                                        v["id"])
    definition = json.dumps(v["definition"], sort_keys=True)
    text = "#%d %s%s\n  %s\n  definition: %s\n  updated %s" % (
        v["id"], N(v["name"]), " (favourite)" if v["favourite"] else "",
        _summary(v["definition"]), definition if ref_fence.for_user() or
        "q" not in v["definition"] else ref_fence.quote(definition, 300),
        v["updated"])
    return v, text


def cmd_add(ctx, args):
    ctx.require_project()
    try:
        definition = json.loads(args.definition)
    except ValueError as e:
        raise ValueError("--definition is not valid JSON: %s" % e) from None
    v = views.add_view(ctx.conn, ctx.project, args.name, definition)
    return v, "saved view #%d %s" % (v["id"], N(v["name"]))


def cmd_delete(ctx, args):
    ctx.require_project()
    v = views.delete_view(ctx.conn, ctx.project, _find(ctx, args.name)["id"])
    return {"deleted": True, "view": v}, "deleted view #%d %s" % (
        v["id"], N(v["name"]))


def register(sub):
    p = cli.add_command(sub, "view", None, "the board's saved views")
    vsub = p.add_subparsers(dest="view_cmd", metavar="COMMAND", required=True)
    cli.add_command(vsub, "list", cmd_list,
                    "the project's saved views, in the board's order")
    sh = cli.add_command(vsub, "show", cmd_show, "one saved view")
    sh.add_argument("name", help="the view's name (or #id)")
    ad = cli.add_command(vsub, "add", cmd_add,
                         "save a view from a JSON definition (for scripts)")
    ad.add_argument("name")
    ad.add_argument("--definition", required=True, metavar="JSON",
                    help='e.g. \'{"owner": ["you"], "pri": ["P0"]}\'')
    dl = cli.add_command(vsub, "delete", cmd_delete, "delete a saved view")
    dl.add_argument("name", help="the view's name (or #id)")
