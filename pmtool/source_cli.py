"""Command-line source management."""

from pmtool import cli, ref_fence, skill_sources, skills

STATES = {
    "proposed": "Proposed", "ready": "Ready", "changed": "Changed",
    "needs_secret": "Needs a secret", "failed": "Last try failed", "removed": "Removed",
}


def _call(ctx, fn, describe):
    try:
        out = fn()
    except skills.Invalid as err:
        if not ctx.json:
            raise
        ctx.exit_code = 2
        return {"error": str(err), "field": err.field}, ""
    except KeyError as err:
        raise cli.PMError(err.args[0]) from None
    return out, describe(out)


def _label(source):
    state = "Paused" if source["paused"] else STATES[source["state"]]
    return "%s  %s  %s" % (source["name"], source["content"], state)


def cmd_list(ctx, args):
    return _call(ctx, lambda: skill_sources.list_sources(ctx.conn),
                 lambda out: "\n".join(map(_label, out["sources"])) or "No sources yet.")


def cmd_status(ctx, args):
    def describe(out):
        lines = [_label(out)]
        for version in ("proposed", "approved"):
            if out[version + "_digest"]:
                lines.append(version.capitalize() + " version " + out[version + "_digest"])
        if out["approval"]:
            lines.append("Approved by %s on %s." %
                         ("the PM" if out["approval"]["approver"] == "pm" else "you",
                          out["approval"]["created"]))
        for name, present in out["secrets"].items():
            lines.append("Secret %s is %s." % (name, "set" if present else "missing"))
        if out["checks"] is not None:
            lines.append("Checks\n" + skills.encode(out["checks"]))
        if out["last_try"] is not None:
            lines.append("Last try\n" + skills.encode(out["last_try"]))
        return "\n".join(lines)

    return _call(ctx, lambda: skill_sources.status(ctx.conn, args.name), describe)


def cmd_show(ctx, args):
    from pmtool import source_review

    def describe(out):
        lines = [ref_fence.block("Protocol", out["protocol"], "source protocol",
                                 plain="Protocol\n" + out["protocol"])]
        if out["code"] is not None:
            lines.extend((source_review.PROTOCOL_NOTE,
                          "Checks\n" + skills.encode(out["checks"]), "Listing"))
            for item in out["listing"]:
                lines.append("%s. Line %s %s %s" %
                             (item["n"], item["line"], item["flag"], ref_fence.quote(item["detail"])))
            lines.extend((source_review.LISTING_NOTE, "Digest " + out["digest"],
                          ref_fence.block("Code", out["code"], "source code",
                                          plain="Code\n" + out["code"])))
        return "\n".join(lines)

    return _call(ctx, lambda: skill_sources.show(ctx.conn, args.name, proposed=args.proposed),
                 describe)


def cmd_add_folder(ctx, args):
    return _call(ctx, lambda: skill_sources.add_folder(ctx.conn, args.name, args.path,
                                                       content=args.content),
                 lambda out: _label(out["source"]))


def cmd_pause(ctx, args):
    return _call(ctx, lambda: skill_sources.pause(ctx.conn, args.name),
                 lambda out: _label(out["source"]))


def cmd_resume(ctx, args):
    return _call(ctx, lambda: skill_sources.resume(ctx.conn, args.name),
                 lambda out: _label(out["source"]))


def cmd_remove(ctx, args):
    return _call(ctx, lambda: skill_sources.remove(ctx.conn, args.name),
                 lambda out: _label(out["source"]))


def register(subparsers):
    if "source" in subparsers.choices:
        commands = cli.subcommands(subparsers, "source")
    else:
        root = cli.add_command(subparsers, "source", None, "Manage saved-job sources")
        commands = root.add_subparsers(dest="source_cmd", required=True)
    cli.add_command(commands, "list", cmd_list, "List sources")
    show = cli.add_command(commands, "show", cmd_show, "Read a source protocol and code")
    show.add_argument("name", metavar="NAME")
    show.add_argument("--proposed", action="store_true", help="Read the proposed version")
    add = cli.add_command(commands, "add-folder", cmd_add_folder, "Add a folder source")
    add.add_argument("name", metavar="NAME")
    add.add_argument("path", metavar="PATH")
    add.add_argument("--content", choices=skill_sources.CONTENTS, required=True)
    for name, handler, help_text in (
            ("status", cmd_status, "Show the source state and approval"),
            ("pause", cmd_pause, "Pause a source"),
            ("resume", cmd_resume, "Resume a source"),
            ("remove", cmd_remove, "Remove a source")):
        cli.add_command(commands, name, handler, help_text).add_argument("name", metavar="NAME")
