"""Command-line source management."""

import json
import os
import sys

from pmtool import cli, hosts, pm_gate, ref_fence, skill_sources, skills
from pmtool import source_approve, source_secrets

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


def _terminal():
    return (hosts.role_of() == "user" and "PM_AGENT" not in os.environ
            and sys.stdin.isatty() and sys.stdout.isatty())


def _counts(counts):
    return ("Read twice in the same window: identical. %d items, %d records, "
            "%.1f KiB, %d clipped, %.1f s." %
            (counts["items"], counts["records"], counts["bytes"] / 1024,
             counts["clipped"], counts["seconds"]))


def _record_text(records):
    return "".join("\n" + json.dumps(record, ensure_ascii=True) for record in records)


def _check_error(error):
    if _terminal():
        detail = error.error
        if detail.diagnostic:
            print("Source stderr: " + json.dumps(detail.diagnostic), file=sys.stderr)
        if detail.reason == "input_changed":
            return error.changed_input(detail.locator)
        if detail.meaning:
            return "%s. %s" % (error, detail.meaning)
        if detail.locator:
            return "%s (record %s)" % (error, detail.locator)
    return str(error)


def cmd_propose(ctx, args):
    project = pm_gate._project(ctx) or ""

    def propose():
        try:
            return source_approve.propose(ctx.conn, args.name, args.folder, project=project)
        except source_approve.CheckFailed as error:
            raise cli.PMError(_check_error(error)) from None

    def describe(out):
        lines = ["Sample: conforms, twice identical.", "Listing"]
        for item in out["listing"]:
            lines.append("%d. Line %d %s: %s %s" %
                         (item["n"], item["line"], item["level"], item["flag"],
                          ref_fence.quote(item["detail"])))
        return "\n".join([*lines, "Proposed %s, version %s." % (args.name, out["digest"])])

    return _call(ctx, propose, describe)


def cmd_approve(ctx, args):
    try:
        out, records = source_approve.approve(ctx.conn, args.name, args.digest, acks=args.ack)
    except source_approve.CheckFailed as error:
        raise cli.PMError(_check_error(error)) from None
    except KeyError as error:
        raise cli.PMError(error.args[0]) from None
    approval = out["source"]["approval"]
    digest = approval["digest"].removeprefix("sha256:")[:12]
    data = dict(name=args.name, digest=approval["digest"], checks=approval["checks"],
                acknowledged=len(approval["acks"]), counts=out["counts"])
    flags = "%d %s acknowledged." % (data["acknowledged"],
                                       "flag" if data["acknowledged"] == 1 else "flags")
    text = ("Sample: conforms, twice identical. Listing: %s\n"
            "%s\nApproved %s, version %s." % (flags, _counts(out["counts"]), args.name, digest))
    if _terminal():
        data["records"] = records
        text += _record_text(records)
    return data, text


def cmd_try(ctx, args):
    if hosts.role_of() != "user" or "PM_AGENT" in os.environ:
        raise cli.PMError(pm_gate.SOURCE_TRY_ONLY_TEXT)
    if not _terminal():
        raise cli.PMError("Use a terminal to try sources.")
    try:
        counts, records = source_approve.try_source(ctx.conn, args.name)
    except source_approve.CheckFailed as error:
        raise cli.PMError(_check_error(error)) from None
    except (KeyError, source_secrets.MissingSecret) as error:
        raise cli.PMError(error.args[0]) from None
    return dict(counts=counts, records=records), _counts(counts) + _record_text(records)


def register(subparsers):
    from pmtool import source_tools_cmd
    root = cli.add_command(subparsers, "source", None, "Manage saved-job sources")
    commands = root.add_subparsers(dest="source_cmd", required=True)
    source_tools_cmd.register(commands)
    propose = cli.add_command(commands, "propose", cmd_propose, "Check and propose a source program")
    propose.add_argument("name", metavar="NAME")
    propose.add_argument("--from", dest="folder", metavar="FOLDER", required=True)
    approve = cli.add_command(commands, "approve", cmd_approve, "Approve a reviewed source proposal")
    approve.add_argument("name", metavar="NAME")
    approve.add_argument("digest", metavar="DIGEST")
    approve.add_argument("--ack", action="append", default=[], type=int, metavar="FLAG",
                         help="Acknowledge a numbered review flag (repeat as needed)")
    cli.add_command(commands, "try", cmd_try, "Read an approved source twice").add_argument(
        "name", metavar="NAME")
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
