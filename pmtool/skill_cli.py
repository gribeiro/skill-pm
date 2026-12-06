"""Terminal commands for Skill board saved jobs."""

import json
import sys

from pmtool import cli, ref_fence, skills, text_mask


def read_json(path, *, max_kib=skills.FILE_BYTES // 1024):
    max_bytes = max_kib * 1024
    try:
        if path == "-":
            raw = sys.stdin.buffer.read(max_bytes + 1)
        else:
            with open(path, "rb") as source:
                raw = source.read(max_bytes + 1)
    except OSError:
        raise skills.Invalid("file", "Could not read the saved job file.") from None
    if len(raw) > max_bytes:
        raise skills.Invalid("file", f"Use a JSON file of at most {max_kib} KiB.")
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise skills.Invalid("file", "Use a UTF-8 JSON object.") from None


def _call(ctx, operation, *args, **kwargs):
    ctx.require_project()
    try:
        return operation(ctx.conn, ctx.project, *args, **kwargs)
    except skills.Invalid as e:
        if not ctx.json:
            raise
        ctx.exit_code = cli._fail(str(e), False)
        return {"error": str(e), "field": e.field}


def _mutation(ctx, operation, label):
    writer = text_mask.cli_writer()
    try:
        out = operation(writer)
    except skills.Invalid as e:
        if not ctx.json:
            raise
        ctx.exit_code = cli._fail(str(e), False)
        out = {"error": str(e), "field": e.field}
    if "job" not in out:
        return out, ""
    job = out["job"]
    if label != "Deleted":
        text_mask.cli_warn(writer, *(job[field] for field in skills.TEXT_LIMITS))
    return out, "%s %s" % (label, job["title"])


def cmd_list(ctx, args):
    out = _call(ctx, skills.list_jobs, args.deleted)
    lines = ["%s  %s" % (job["slug"], ref_fence.quote(job["title"]))
             for job in out.get("jobs", [])]
    return out, "\n".join(lines) or ("No saved jobs yet." if "jobs" in out else "")


def cmd_show(ctx, args):
    out = _call(ctx, skills.show, args.slug)
    if "job" not in out:
        return out, ""
    job = out["job"]
    title = "%s  %s" % (job["slug"], ref_fence.quote(job["title"]))
    body = "\n\n".join(filter(None, (job["description"], job["instructions"])))
    text = ref_fence.block("Saved job instructions", body,
                           "the description and instructions for a saved job")
    return out, "%s\nRevision %d\n%s" % (title, job["revision"], text)


def cmd_add(ctx, args):
    return _mutation(ctx, lambda writer: _call(ctx, skills.add, read_json(args.file),
                                               writer=writer), "Saved")


def cmd_edit(ctx, args):
    return _mutation(ctx, lambda writer: _call(
        ctx, skills.edit, args.slug, {
            "revision": skills.decimal("revision", args.revision),
            "changes": read_json(args.file)}, writer=writer), "Saved")


def cmd_copy(ctx, args):
    body = {"slug": args.new_slug, "builtin_version": args.builtin_version}
    if args.title is not None:
        body["title"] = args.title
    return _mutation(ctx, lambda writer: _call(ctx, skills.copy, args.slug, body,
                                               writer=writer), "Copied")


def cmd_delete(ctx, args):
    return _mutation(ctx, lambda _: _call(ctx, skills.delete, args.slug,
                                         skills.decimal("revision", args.revision)),
                     "Deleted")


def register(subparsers):
    root = cli.add_command(subparsers, "skill", None,
                           "Manage saved jobs for the Skill board")
    commands = root.add_subparsers(dest="skill_cmd", required=True)
    ls = cli.add_command(commands, "list", cmd_list, "List saved jobs")
    ls.add_argument("--deleted", action="store_true", help="include deleted jobs")
    show = cli.add_command(commands, "show", cmd_show, "Show a saved job")
    show.add_argument("slug", metavar="SLUG")
    add = cli.add_command(commands, "add", cmd_add, "Add a saved job")
    add.add_argument("--file", metavar="PATH", required=True, help="JSON file or - for stdin")
    edit = cli.add_command(commands, "edit", cmd_edit, "Edit a saved job")
    edit.add_argument("slug", metavar="SLUG")
    edit.add_argument("--revision", metavar="N", required=True)
    edit.add_argument("--file", metavar="PATH", required=True, help="JSON file or - for stdin")
    copy = cli.add_command(commands, "copy", cmd_copy, "Copy a saved job")
    copy.add_argument("slug", metavar="SLUG")
    copy.add_argument("--slug", dest="new_slug", metavar="NEW", required=True)
    copy.add_argument("--title", metavar="TITLE")
    copy.add_argument("--builtin-version", action="store_true")
    delete = cli.add_command(commands, "delete", cmd_delete, "Delete a saved job")
    delete.add_argument("slug", metavar="SLUG")
    delete.add_argument("--revision", metavar="N", required=True)
    from pmtool import skill_run_cmd  # run, stop, history, result, answer
    skill_run_cmd.register(commands)
    from pmtool import skill_schedule_cmd
    skill_schedule_cmd.register(commands)
    from pmtool import skill_draft_cmd  # start, answer, save, cancel, ...
    skill_draft_cmd.register(commands)
