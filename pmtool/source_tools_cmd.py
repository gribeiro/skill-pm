"""Reader-side commands, registered alongside the source store commands."""
import os
import stat
import sys

from pmtool import cli, db, model_registry, ref_fence, skill_sources, source_versions
from pmtool import source_protocol, source_records, source_run, source_secrets


def _read_file(path, cap, label):
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise ValueError("Use a regular %s file." % label)
            return file.read(cap)
    except OSError:
        raise ValueError("Could not read the %s file." % label) from None


def _planted_secret(path):
    raw = _read_file(path, 4097, "synthetic secret")
    try:
        value = raw.decode("utf-8")
    except UnicodeDecodeError:
        value = ""
    if not source_records.utf8(value, 1, 4096):
        raise ValueError("Use a synthetic secret of 1 to 4096 UTF-8 bytes.")
    return value


def cmd_check_output(_ctx, args):
    try:
        version = source_protocol.load_version(args.folder, author_folder=True)
    except source_records.SourceError as exc:
        raise ValueError(exc.reason) from None
    cap = source_records.STDOUT_BYTES + 1
    raw = (sys.stdin.buffer.read(cap) if args.file == "-"
           else _read_file(args.file, cap, "output"))
    secrets = (_planted_secret(args.secret_file),) if args.secret_file is not None else ()
    try:
        rows = source_run.check_output(version.protocol, args.mode, raw, status=args.status,
                                       secrets=secrets)
    except source_records.SourceError as exc:
        if exc.meaning is not None:
            return {"reason": exc.reason}, "Output conforms. Declared error: %s." % exc.reason
        # The validator supplies a fixed field label or a name from the protocol.
        details = [exc.reason]
        if exc.index is not None:
            details.append(str(exc.index))
        if exc.field is not None:
            details.append(ref_fence.ident(exc.field))
        raise ValueError(" ".join(details)) from None
    key = "items" if args.mode == "fetch" else "records"
    return {key: len(rows)}, "Output conforms. %d %s." % (len(rows), key)


def _declared(conn, name, key):
    try:
        row = skill_sources.by_name(conn, name)
    except KeyError:
        raise ValueError("Unknown source.") from None
    if row["kind"] != "program" or row["state"] == "removed":
        raise ValueError("Unknown source.")
    root = source_versions.directory(conn) / name
    for label in ("proposed", "approved"):
        expected = row[label + "_digest"]
        if not expected:
            continue
        try:
            version = source_protocol.load_version(root / label, name=name)
        except source_records.SourceError:
            continue
        if (source_versions.digest_files(version.files) == expected
                and key in version.protocol.secrets):
            return row["id"], expected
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
    with skill_sources.lock_name(conn, args.name), db.write_tx(conn):
        if _declared(conn, args.name, args.key) != source_id:
            raise ValueError("The source changed while entering its secret.")
        if present:
            source_secrets.store(path, args.name, args.key, value)
        else:
            source_secrets.remove(path, args.name, [args.key])
        status = skill_sources.status(conn, args.name)
        state = status["state"]
        row = skill_sources.by_name(conn, args.name)
        if state != row["state"] and state != "changed":
            conn.execute("UPDATE skill_sources SET state=? WHERE id=?", (state, row["id"]))
        skill_sources._event(conn)
    return {"name": args.name, "key": args.key, "set": present}, (
        "Source secret saved." if present else "Source secret removed.")


def register(commands):
    check = cli.add_command(commands, "check-output", cmd_check_output,
                            "Validate source output against a protocol")
    check.add_argument("--from", dest="folder", metavar="FOLDER", required=True)
    check.add_argument("--mode", choices=("fetch", "map"), required=True)
    check.add_argument("--file", metavar="PATH", required=True, help="JSON file or - for stdin")
    check.add_argument("--status", type=int, default=0, metavar="N",
                       help="Simulated exit status (default 0, use 3 for a declared error)")
    check.add_argument("--secret-file", metavar="PATH",
                       help="Scan for the exact synthetic secret in this UTF-8 file")
    secret = cli.add_command(commands, "secret", cmd_secret, "Manage a named source secret")
    secret.add_argument("name", metavar="NAME")
    secret.add_argument("key", metavar="KEY")
    secret.add_argument("--remove", action="store_true")
