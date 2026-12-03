"""Human terminal commands for installation-wide saved-job sources."""

import getpass
import json
import sys
import warnings

from pmtool import cli, hosts, ref_fence, skill_sources, skills, text_mask

LIMIT = 8 * 1024
STATES = {
    "unchecked": "Check access", "ready": "Ready", "needs_access": "Needs access",
    "unavailable": "Unavailable", "disconnected": "Disconnected",
}


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate fields")
    return obj


def _file(path):
    try:
        with open(path, "rb") as source:
            raw = source.read(LIMIT + 1)
    except OSError:
        raise skills.Invalid("file", "Could not read the source file.") from None
    if len(raw) > LIMIT:
        raise skills.Invalid("file", "Use a JSON file of at most 8 KiB.")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
    except (ValueError, RecursionError):
        raise skills.Invalid("file", "Use a UTF-8 JSON object with distinct fields.") from None


def _call(ctx, fn, describe):
    if hosts.role_of() != "user":
        raise cli.PMError(skill_sources.HUMAN_ONLY)
    try:
        out = fn()
    except skills.Invalid as err:
        if not ctx.json:
            raise
        ctx.exit_code = 2
        return {"error": str(err), "field": err.field}, ""
    return out, describe(out)


def _label(source):
    return "%s  %s  %s" % (source["id"], ref_fence.quote(source["name"]),
                          STATES[source["state"]])


def _id(args):
    return skills.decimal("id", args.id)


def cmd_list(ctx, args):
    return _call(ctx, lambda: skill_sources.list_sources(ctx.conn),
                 lambda out: "\n".join(map(_label, out["sources"])) or "No sources connected.")


def cmd_connect(ctx, args):
    return _call(ctx, lambda: skill_sources.connect(
        ctx.conn, _file(args.file), writer=text_mask.USER),
        lambda out: _label(out["source"]))


def cmd_targets(ctx, args):
    return _call(ctx, lambda: skill_sources.targets(args.kind),
                 lambda out: "\n".join("%s  %s" % (ref_fence.quote(item["id"]),
                                                   ref_fence.quote(item["name"]))
                                       for item in out["targets"]))


def cmd_check(ctx, args):
    def describe(out):
        source = out["source"]
        label = _label(source)
        if source["kind"] in ("apple_notes", "apple_calendar") and source["state"] == "needs_access":
            label += "\nCheck access from the terminal that starts the board."
        return label

    return _call(ctx, lambda: skill_sources.check(ctx.conn, _id(args), foreground=True), describe)


def _password():
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("IMAP app password: ")
    except (getpass.GetPassWarning, OSError, EOFError, KeyboardInterrupt):
        raise skills.Invalid("password", "Enter the password in a terminal.") from None
    if not password or any(ord(char) < 32 or ord(char) == 127 for char in password):
        raise skills.Invalid("password", "Enter a non-empty app password.")
    return password


def cmd_set_password(ctx, args):
    def run():
        if not sys.stdin.isatty():
            raise skills.Invalid("password", "Enter the password in a terminal.")
        return skill_sources.set_password(ctx.conn, _id(args), _password)

    return _call(ctx, run, lambda out: "Check access to %s." % out["source"]["name"])


def cmd_disconnect(ctx, args):
    def describe(out):
        text = _label(out["source"])
        if out["credential_removed"] is False:
            text += "\nCould not remove the Keychain item. Disconnect again to retry."
        return text

    return _call(ctx, lambda: skill_sources.disconnect(ctx.conn, _id(args)), describe)


def register(subparsers):
    root = cli.add_command(subparsers, "source", None, "Manage local source connections")
    commands = root.add_subparsers(dest="source_cmd", required=True)
    cli.add_command(commands, "list", cmd_list, "List source connections")
    connect = cli.add_command(commands, "connect", cmd_connect, "Connect a source")
    connect.add_argument("--file", metavar="PATH", required=True, help="UTF-8 JSON file")
    targets = cli.add_command(commands, "targets", cmd_targets, "List Apple source targets")
    targets.add_argument("kind", metavar="apple_notes|apple_calendar")
    for name, handler, help_text in (
            ("set-password", cmd_set_password, "Set an IMAP app password"),
            ("check", cmd_check, "Check source access"),
            ("disconnect", cmd_disconnect, "Disconnect a source")):
        cli.add_command(commands, name, handler, help_text).add_argument("id", metavar="ID")
