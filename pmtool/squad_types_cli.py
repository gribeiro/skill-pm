"""``pm squad type list|show|new``: the squad types (:mod:`pmtool.squad_types`;
docs/squad-types.md).

``list`` prints every type pm can find, with where it comes from, and the
names whose file pm won't use with the reason; ``show NAME`` prints the
whole file as pm read it, with its path and digest, as the user reads it
before accepting it; ``new NAME [--from TYPE] [--in-repo]`` copies a type's
file, byte for byte, into the user's folder (or the repository's) for
editing and prints the path.

Who may run ``new``: anyone, an agent too. A copy grants nothing: a type
that isn't built in is used only once the user has accepted that exact
file (its digest) with ``pm squad type accept`` (only the user:
:mod:`pmtool.squad_grants_cli`); until then a new file is a proposal, as
a type file written on a branch is (spike section 3, "Who may write a
type"). It never overwrites a file. ``list`` and ``show`` say, for the
project, whether a type that isn't built in is accepted, not accepted,
or changed since it was accepted.

For an agent reader the text of a type is reference data: the file's text
is fenced and a description or check command that isn't pm's own is quoted
(:mod:`pmtool.ref_fence`); ``--json`` is data, as it is everywhere."""

import os

from pmtool import cli, ref_fence, squad_types as st


def _desc(t):
    if t["built_in"]:
        return t["description"]
    return ref_fence.quote(t["description"], st.MAX_DESCRIPTION)


def _where(t):
    return "built in" if t["built_in"] else "not built in"


def _accepted(ctx):
    """The project's acceptances, or None outside a known project."""
    try:
        project = ctx.project
    except Exception:  # noqa: BLE001 - no project: nothing accepted shown
        return None
    if not project:
        return None
    from pmtool import db, squad_type_use
    if db.get_project(ctx.conn, project) is None:
        return None
    return squad_type_use.read(ctx.conn, project)["accepted"]


def _with_acceptance(row, t, accepted):
    """``row`` with ``acceptance`` (``pmtool.squad_grants.acceptance``;
    None outside a project)."""
    from pmtool import squad_grants
    row["acceptance"] = (squad_grants.acceptance(t, accepted)
                         if accepted is not None else None)
    return row


def _state(row):
    acc = row.get("acceptance") or {}
    return acc.get("state") or _where(row)


def cmd_type_list(ctx, args):
    types, broken = st.load_all(ctx.repo)
    accepted = _accepted(ctx)
    rows = [_with_acceptance(st.summary(t), t, accepted)
            for t in types.values()]
    bad = [{k: b[k] for k in ("name", "origin", "path", "error")}
           for b in broken.values()]
    # A broken file's name may be anything (it is why it is broken): it
    # is quoted for an agent and never sets the column's width.
    width = max([len(n) for n in list(types) + list(broken)
                 if st.NAME_RE.match(n)] + [4])
    lines = []
    for r in rows:
        lines.append("%-*s  %-8s  %-12s  %-8s  %-22s  %s" % (
            width, r["name"], r["origin"], _state(r), r["delivers"],
            ", ".join(r["review"]), _desc(r)))
        if r.get("overrides"):
            lines.append("%*s  (overrides the %s one)"
                         % (width, "", r["overrides"]))
    for b in bad:
        lines.append("%-*s  %-8s  broken: pm won't use it until the file "
                     "is fixed or removed" % (width, ref_fence.name(
                         b["name"]), b["origin"]))
        lines.append("%*s  %s" % (width, "", b["error"]))
    text = "\n".join(lines) or "no squad types"
    return {"types": rows, "broken": bad}, text


def cmd_type_show(ctx, args):
    t = st.get(args.name, ctx.repo)
    out, text = cmd_type_show_of(t, _accepted(ctx))
    return out, text


def cmd_type_show_of(t, accepted=None):
    """``(data, text)`` of ``pm squad type show`` for loaded type ``t``
    (also what ``pm squad type accept`` prints before it records the
    acceptance); ``accepted``: the project's acceptances, or None."""
    out = _with_acceptance(st.summary(t, text=True), t, accepted)

    def own(v):  # a value someone else wrote, in one of pm's lines
        return v if t["built_in"] else ref_fence.quote(v, st.MAX_CHECK)

    head = ["%s (%s, %s): %s" % (t["name"], t["origin"], _where(t),
                                 _desc(t)),
            "  file: %s" % t["path"],
            "  digest: %s" % t["digest"],
            "  delivers: %s" % t["delivers"],
            "  review: %s" % ", ".join(t["review"]),
            "  check: %s" % (own(t["check"]) if t["check"] else "none"),
            "  needs: %s" % (", ".join(t["needs"]) or "nothing"),
            "  scope: %s" % (", ".join(t["scope"]) or "none (the squad's own)"),
            "  template: %s" % (t["template"] or "none")]
    if t.get("overrides"):
        head.append("  overrides the %s type of the same name"
                    % t["overrides"])
    if not t["built_in"]:
        acc = out.get("acceptance") or {}
        state = {
            "accepted": "  accepted: you accepted this exact file (its "
                        "digest) for this project",
            "changed": "  changed since you accepted it: you accepted "
                       "digest %s; run `pm squad type accept %s` to accept "
                       "this version" % (acc.get("accepted_digest"),
                                         t["name"]),
        }.get(acc.get("state"), "  not accepted: you accept this exact file "
                                "(its digest) before a squad uses it, with "
                                "`pm squad type accept %s`" % t["name"])
        head.append(state)
    if t["masked"]:
        head.append("  pm masked what looked like a secret in the file")
    body = t["text"].rstrip("\n")
    body = ref_fence.block("The type file %s.md as pm read it" % t["name"],
                           body, "what the type's author wrote")
    return out, "\n".join(head) + "\n\n" + body


def cmd_type_new(ctx, args):
    name = args.name
    if not st.NAME_RE.match(name or ""):
        raise ValueError("%s is not a plain slug: a type's name is "
                         "lowercase letters, digits and dashes, at most 48"
                         % ref_fence.named(name))
    source = args.source or (name if name in st.BUILTINS else "build")
    if not st.NAME_RE.match(source):
        raise ValueError("%s is not a squad type's name"
                         % ref_fence.named(source))
    src = st.get(source, ctx.repo)
    if args.in_repo:
        d = st.project_dir(ctx.repo)
        if not d:
            raise ValueError("--in-repo needs a git repository: run it "
                             "inside one or pass --repo")
        origin = "project"
    else:
        d = st.user_dir()
        origin = "user"
    path = os.path.join(d, name + ".md")
    with open(src["path"], "rb") as f:
        data = f.read()
    os.makedirs(d, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise ValueError("%s already exists; pm never overwrites a type "
                         "file: edit it, or pick another name" % path) \
            from None
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    types, _ = st.load_all(ctx.repo)
    win = types.get(name)
    hides = [o for o, dd in st.dirs(ctx.repo)
             if dd and dd != d and os.path.isfile(os.path.join(dd, name
                                                               + ".md"))]
    data_out = {"name": name, "path": path, "origin": origin,
                "from": source, "from_origin": src["origin"],
                "digest": st.digest(data),
                "overrides": [o for o in hides
                              if st.ORIGINS.index(o)
                              < st.ORIGINS.index(origin)],
                "overridden_by": [o for o in hides
                                  if st.ORIGINS.index(o)
                                  > st.ORIGINS.index(origin)]}
    lines = ["Copied squad type %s (%s) to %s" % (source, src["origin"],
                                                  path)]
    for o in data_out["overrides"]:
        lines.append("It overrides the %s type %s." % (o, name))
    for o in data_out["overridden_by"]:
        lines.append("The %s type %s wins over it here; this copy is used "
                     "where that one isn't." % (o, name))
    if win is None:
        lines.append("pm can't use it here yet: `pm squad type show %s` "
                     "says why." % name)
    lines.append("Edit it in any editor, then check it with `pm squad type "
                 "show %s`. A squad will use it only once you accept this "
                 "exact file." % name)
    return data_out, "\n".join(lines)


def cmd_type_brief(ctx, args):
    """The framed worker text of a task's squad type, for the lead to put
    in the worker's prompt (``pm worker launch`` adds it by itself)."""
    from pmtool import squad_type_use
    ctx.require_project()
    t = cli._get_task(ctx, args.task)
    try:
        repo = ctx.repo_root()
    except Exception:  # noqa: BLE001 - no repository: the user's and pm's
        repo = None
    block, summ = squad_type_use.for_worker(ctx.conn, ctx.project, t, repo)
    out = {"task": t["slug"], "squad": t.get("squad"), "type": summ,
           "text": block, "chars": len(block)}
    if block:
        return out, block.rstrip("\n")
    if not t.get("squad") or summ is None:
        return out, ("task %s is in no squad: no squad type text to add"
                     % t["slug"])
    return out, ("squad %s is of type %s, which adds nothing to a worker's "
                 "brief" % (t["squad"], summ["name"]))


def register(subparsers):
    ssub = cli.subcommands(subparsers, "squad")
    p = cli.add_command(ssub, "type", None,
                        "squad types: what kind of work a squad does "
                        "(docs/squad-types.md)")
    sub = p.add_subparsers(dest="squad_type_cmd", metavar="COMMAND",
                           required=True)
    cli.add_command(sub, "list", cmd_type_list,
                    "list the squad types: name, where it comes from, what "
                    "it delivers, how it is reviewed")
    s = cli.add_command(sub, "show", cmd_type_show,
                        "print a squad type's file as pm read it, with its "
                        "path and digest")
    s.add_argument("name")
    n = cli.add_command(sub, "new", cmd_type_new,
                        "copy a squad type to your folder for editing "
                        "(never overwrites)")
    n.add_argument("name")
    n.add_argument("--from", dest="source", metavar="TYPE",
                   help="the type to copy (default: NAME when it is built "
                        "in, else build)")
    from pmtool import squad_grants_cli
    squad_grants_cli.register_type(sub)
    b = cli.add_command(sub, "brief", cmd_type_brief,
                        "the worker text of a task's squad type, framed, to "
                        "put in the worker's prompt")
    b.add_argument("--task", required=True, metavar="SLUG",
                   help="the task the worker is for")
    n.add_argument("--in-repo", dest="in_repo", action="store_true",
                   help="copy it into the repository's .pm/templates/squads/ "
                        "instead of your pm home")
