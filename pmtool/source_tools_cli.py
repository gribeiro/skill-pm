"""Reader-side commands, registered alongside the source store commands."""
import os
import sqlite3
from pathlib import Path
import stat
import sys

from pmtool import cli, db, home, model_registry
from pmtool import source_protocol, source_records, source_run, source_secrets


def cmd_check_output(_ctx, args):
    try:
        version = source_protocol.load_version(args.folder)
    except source_records.SourceError as exc:
        raise ValueError(exc.reason) from None
    cap = source_records.STDOUT_BYTES + 1
    if args.file == "-":
        raw = sys.stdin.buffer.read(cap)
    else:
        try:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(args.file, flags), "rb") as output:
                if not stat.S_ISREG(os.fstat(output.fileno()).st_mode):
                    raise ValueError("Use a regular output file.")
                raw = output.read(cap)
        except OSError:
            raise ValueError("Could not read the output file.") from None
    try:
        rows = source_run.check_output(version.protocol, args.mode, raw)
    except source_records.SourceError as exc:
        # No program output, even an invalid field name, reaches the terminal.
        raise ValueError(exc.reason) from None
    key = "items" if args.mode == "fetch" else "records"
    return {key: len(rows)}, "Output conforms. %d %s." % (len(rows), key)


def _declared(conn, name, key):
    try:
        registered = conn.execute(
            "SELECT id FROM skill_sources WHERE name = ? AND kind = 'program'"
            " AND state != 'removed'", (name,)).fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such table: skill_sources":
            raise
        registered = None
    if registered is None:
        raise ValueError("Unknown source.")
    root = Path(home.pm_home()) / "sources" / name
    for label in ("proposed", "approved"):
        try:
            version = source_protocol.load_version(root / label, name=name)
        except source_records.SourceError:
            continue
        if key in version.protocol.secrets:
            return registered[0]
    raise ValueError("That source does not declare this secret.")


def cmd_secret(ctx, args):
    source_secrets.require_terminal()
    source_secrets.account(args.name, args.key)
    conn = ctx.conn
    source_id = _declared(conn, args.name, args.key)
    present = not args.remove
    value = source_secrets.prompt() if present else None
    path = model_registry.db_file(conn)
    # Recheck after entry, serialized with the store's write transaction,
    # so removal during the prompt cannot recreate a deleted secret.
    with db.write_tx(conn):
        if _declared(conn, args.name, args.key) != source_id:
            raise ValueError("The source changed while entering its secret.")
        if present:
            source_secrets.store(path, args.name, args.key, value)
        else:
            source_secrets.remove(path, args.name, [args.key])
    return {"name": args.name, "key": args.key, "set": present}, (
        "Source secret saved." if present else "Source secret removed.")


def register(subparsers):
    if "source" in subparsers.choices:
        commands = cli.subcommands(subparsers, "source")
    else:
        root = cli.add_command(subparsers, "source", None, "Manage saved-job sources")
        commands = root.add_subparsers(dest="source_cmd", required=True)
    check = cli.add_command(commands, "check-output", cmd_check_output,
                            "Validate source output against a protocol")
    check.add_argument("--from", dest="folder", metavar="FOLDER", required=True)
    check.add_argument("--mode", choices=("fetch", "map"), required=True)
    check.add_argument("--file", metavar="PATH", required=True, help="JSON file or - for stdin")
    secret = cli.add_command(commands, "secret", cmd_secret, "Manage a named source secret")
    secret.add_argument("name", metavar="NAME")
    secret.add_argument("key", metavar="KEY")
    secret.add_argument("--remove", action="store_true")
