"""``pm task relate`` and ``pm task unrelate``: duplicate and related
links between tasks (see :mod:`pmtool.relations`). Sub-tasks are set with
``pm task add --parent`` and ``pm task update --parent``."""

from pmtool import cli, relations
from pmtool.gitops import GitError


def _repo(ctx):
    """The main checkout for the unmerged-commits check, or None."""
    try:
        return ctx.repo_root()
    except GitError:
        return None


def cmd_relate(ctx, args):
    ctx.require_project()
    a, b = cli._slug(args.slug), cli._slug(args.other)
    repo = _repo(ctx) if args.kind == "duplicate" and not args.force \
        else None
    before = relations.open_children(ctx.conn, ctx.project, a)
    t = relations.relate(ctx.conn, ctx.project, a, args.kind, b,
                         force=args.force, repo=repo)
    if args.kind == "duplicate":
        text = "marked %s a duplicate of %s (moved to done; detail kept)" \
            % (t["slug"], b)
        moved = [c for c in before
                 if c not in relations.open_children(ctx.conn, ctx.project,
                                                     t["slug"])]
        if moved:
            text += "\n%s %s now top level" % (
                ", ".join(moved), "is" if len(moved) == 1 else "are")
    else:
        text = "related %s and %s" % (t["slug"], b)
    return t, text


def cmd_unrelate(ctx, args):
    ctx.require_project()
    out = relations.unrelate(ctx.conn, ctx.project, cli._slug(args.slug),
                             cli._slug(args.other), kind=args.kind)
    lines = []
    for r in out["removed"]:
        if r["kind"] == "duplicate":
            lines.append("%s is no longer a duplicate of %s (its status is "
                         "unchanged; `pm task move %s backlog` reopens it)"
                         % (r["task"], r["other"], r["task"]))
        else:
            lines.append("%s and %s are no longer related"
                         % (r["task"], r["other"]))
    return out, "\n".join(lines)


def register(subparsers):
    tsub = cli.subcommands(subparsers, "task")
    r = cli.add_command(tsub, "relate", cmd_relate,
                        "link two tasks: A duplicate B (A is a duplicate of "
                        "B and moves to done) or A related B")
    r.add_argument("slug", metavar="A")
    r.add_argument("kind", choices=relations.KINDS)
    r.add_argument("other", metavar="B")
    r.add_argument("--force", action="store_true",
                   help="mark a duplicate even if its branch has unmerged "
                        "commits, a run is unfinished or it has open "
                        "sub-tasks (they become top-level tasks)")
    u = cli.add_command(tsub, "unrelate", cmd_unrelate,
                        "remove the links between two tasks")
    u.add_argument("slug", metavar="A")
    u.add_argument("other", metavar="B")
    u.add_argument("--kind", choices=relations.KINDS,
                   help="only this kind of link")
