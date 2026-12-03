"""Installation-wide source metadata and project-scoped saved-job grants."""

import contextlib
import fcntl
import json
import os
import re
import unicodedata
from pathlib import Path

from pmtool import db, skills
from pmtool.pm_gate import SOURCE_USER_ONLY_TEXT as HUMAN_ONLY

KINDS = dict(folder="notes", imap="mail", apple_notes="notes",
             apple_calendar="calendar", mcp=None)
CONFIG_FIELDS = {
    "folder": ("root",),
    "imap": ("host", "account", "mailbox"),
    "apple_notes": ("container_id",),
    "apple_calendar": ("container_id",),
    "mcp": ("port", "server", "version", "kind", "scope_id"),
}
CHECK_STATES = ("ready", "needs_access", "unavailable")
CHANGED = "skill_source_change"
UNKNOWN = "Unknown source."
DISCONNECTED = "This source was disconnected."
PASSWORDS_HOME_ONLY = "Passwords are stored only for the real data folder."
PROFILE_UNAVAILABLE = "This model runner cannot read sources with tools disabled."
SOURCE_COMMANDS = frozenset(("kb add", "triage add", "skill done"))
MAX_SOURCES = 32
MAX_GRANTS = 4
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _keys(obj, allowed, field):
    if not isinstance(obj, dict) or obj.keys() != set(allowed):
        raise skills.Invalid(field, "Use exactly the fields for this source.")
    return obj


def _text(field, value, limit, *, ascii_only=False):
    if isinstance(value, str) and any(
            unicodedata.category(char) == "Cc" or char in "\u2028\u2029"
            for char in value):
        raise skills.Invalid(field, "Remove control characters.")
    text = skills._text(field, value, 1, limit)
    if ascii_only and not re.fullmatch(r"[ -~]+", text):
        raise skills.Invalid(field, "Use printable ASCII text.")
    return skills._identifier(field, text)


def _config(kind, value):
    config = _keys(value, CONFIG_FIELDS[kind], "config")
    if kind == "folder":
        root = _text("root", config["root"], 1024)
        if not os.path.isabs(root):
            raise skills.Invalid("root", "Choose an absolute folder path.")
        return {"root": root}
    if kind == "imap":
        host = _text("host", config["host"], 253, ascii_only=True)
        if not all(HOST_LABEL.fullmatch(part) for part in host.split(".")) or not any(
                char.isalpha() for char in host.split(".")[-1]):
            raise skills.Invalid("host", "Use an IMAP server DNS name.")
        return dict(host=host, **{
            field: _text(field, config[field], 128, ascii_only=True)
            for field in ("account", "mailbox")})
    if kind == "mcp":
        content = config["kind"]
        if content not in ("mail", "notes", "calendar"):
            raise skills.Invalid("config", "Choose mail, notes or calendar.")
        return dict(port=skills._int("port", config["port"], 1, 65535),
                    kind=content, **{
            field: _text(field, config[field], 128)
            for field in ("server", "version", "scope_id")})
    return {"container_id": _text("container_id", config["container_id"], 256)}


def _row(conn, source_id):
    skills._int("id", source_id, 1, 2**63 - 1)
    row = conn.execute("SELECT * FROM skill_sources WHERE id = ?", (source_id,)).fetchone()
    if row is None:
        raise KeyError(UNKNOWN)
    return row


def _live(conn, source_id):
    row = _row(conn, source_id)
    if row["disconnected"]:
        raise skills.Conflict(DISCONNECTED)
    return row


def public(row):
    out = {field: row[field] for field in
           ("id", "kind", "name", "state", "created", "checked", "disconnected")}
    kind = out["kind"]
    out["content_kind"] = (json.loads(row["config_json"])["kind"]
                           if kind == "mcp" and row["config_json"] else KINDS[kind])
    return out


def list_sources(conn):
    rows = conn.execute("SELECT * FROM skill_sources WHERE disconnected IS NULL"
                        " ORDER BY name COLLATE NOCASE, id")
    return {"sources": [public(row) for row in rows]}


def _folder_identity(conn, root):
    """Open each path component without following symlinks and pin the root."""
    parts = root.split("/")[1:]
    if not parts or any(not part or part.startswith(".") for part in parts):
        raise OSError("Unsupported source folder")
    path = Path(root)
    from pmtool import home, model_registry
    database = model_registry.db_file(conn)
    protected = [Path.home() / ".skillpm",
                 Path.home() / ".servicepm", Path.home() / ".claude",
                 Path.home() / ".codex"]
    protected.append(Path(home.resolve(strict=False).home))
    if database:
        protected.append(Path(database).parent)
    if any(path.is_relative_to(Path(directory).resolve()) for directory in protected):
        raise OSError("Unsupported source folder")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open("/", flags)
    try:
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        stat = os.fstat(fd)
        return {"device": stat.st_dev, "inode": stat.st_ino}
    finally:
        os.close(fd)


def _folder_config(conn, config):
    try:
        return dict(config, **_folder_identity(conn, config["root"]))
    except OSError:
        raise skills.Invalid("root", "The selected folder could not be opened.") from None


def _event(conn):
    # The global refresh carries no source IDs, names or scope information.
    db.log_event(conn, "", CHANGED, None, {})


def _credential_backend(conn):
    from pmtool import source_keychain
    try:
        return source_keychain.backend(conn)
    except source_keychain.Unavailable:
        raise skills.Conflict(PASSWORDS_HOME_ONLY) from None


def connect(conn, body, *, writer):
    _keys(body, ("kind", "name", "config"), "body")
    kind = body["kind"]
    if not isinstance(kind, str) or kind not in KINDS:
        raise skills.Invalid("kind", "Choose a source type.")
    name = _text("name", body["name"], 80)
    config = _config(kind, body["config"])
    if kind == "folder":
        config = _folder_config(conn, config)
    if kind == "imap":
        _credential_backend(conn)

    def change(prepared):
        name = _text("name", prepared["name"], 80)
        if conn.execute("SELECT 1 FROM skill_sources WHERE name = ? COLLATE NOCASE"
                        " AND disconnected IS NULL", (name,)).fetchone():
            raise skills.Conflict("A source already uses this name.")
        if conn.execute("SELECT count(*) FROM skill_sources WHERE disconnected IS NULL"
                        ).fetchone()[0] >= MAX_SOURCES:
            raise skills.Conflict("Connect up to 32 sources.")
        now = db.now()
        state = "ready" if kind == "folder" else "unchecked"
        source_id = conn.execute(
            "INSERT INTO skill_sources (kind,name,config_json,state,created,checked)"
            " VALUES (?,?,?,?,?,?)", (kind, name, skills.encode(config), state, now,
                                     now if state == "ready" else None)).lastrowid
        return {"source": public(_row(conn, source_id))}, {}

    return db.log_event(conn, "", CHANGED, None, change=change, writer=writer,
                        text_fields={"name": name})


@contextlib.contextmanager
def _lock(conn, source_id):
    from pmtool import model_registry
    _row(conn, source_id)
    path = Path(model_registry.db_file(conn) or db.db_path())
    locks = path.parent / (path.name + ".source-locks")
    locks.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(locks / str(source_id), os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _check_reader(conn, row, foreground):
    config = json.loads(row["config_json"])
    if row["kind"] == "folder":
        try:
            identity = _folder_identity(conn, config["root"])
        except OSError:
            return "unavailable"
        return "ready" if all(config[key] == val for key, val in identity.items()) else "unavailable"
    try:
        from pmtool import source_readers
        state = source_readers.check(row["kind"], config, source_id=row["id"],
                                     foreground=foreground)
    except Exception:
        # Adapters may throw on transport or system access. Their diagnostics
        # can carry credentials and must never leave this boundary.
        return "unavailable"
    return state if state in CHECK_STATES else "unavailable"


def check(conn, source_id, *, foreground=False):
    with _lock(conn, source_id):
        row = _live(conn, source_id)
        state = _check_reader(conn, row, foreground)
        with db.write_tx(conn):
            _live(conn, source_id)
            conn.execute("UPDATE skill_sources SET state = ?, checked = ? WHERE id = ?",
                         (state, db.now(), source_id))
            _event(conn)
            return {"source": public(_row(conn, source_id))}


def targets(kind):
    if kind not in ("apple_notes", "apple_calendar"):
        raise skills.Invalid("kind", "Choose apple_notes or apple_calendar.")
    try:
        from pmtool import source_readers
        items = source_readers.targets(kind)
    except Exception:
        raise skills.Conflict("Check access from the terminal that starts the board.") from None
    return {"targets": [{"id": item["id"], "name": item["name"]} for item in items]}


def set_password(conn, source_id, read_password):
    row = _live(conn, source_id)
    if row["kind"] != "imap":
        raise skills.Invalid("id", "Only IMAP sources use a password.")
    backend = _credential_backend(conn)
    if _open_runs(conn, source_id):
        raise skills.Conflict("A saved job using this source has an open run.")
    password = read_password()
    with _lock(conn, source_id):
        with db.write_tx(conn):
            _live(conn, source_id)
            if _open_runs(conn, source_id):
                raise skills.Conflict("A saved job using this source has an open run.")
            conn.execute("UPDATE skill_sources SET state = 'unchecked', checked = NULL"
                         " WHERE id = ?", (source_id,))
            _event(conn)
        try:
            backend.replace(source_id, password)
        except Exception:
            raise skills.Conflict("Could not save the password in Keychain.") from None
        finally:
            del password
        return {"source": public(_row(conn, source_id))}


def _open_runs(conn, source_id):
    # A grant cannot change while its job has an open run. The run snapshot
    # also carries the source IDs for the read/delivery/settlement guards.
    return conn.execute(
        "SELECT r.* FROM skill_runs r JOIN skill_job_sources g"
        " ON r.project = g.project AND r.job_id = g.job_id"
        " WHERE g.source_id = ? AND r.state IN " + skills.OPEN_SQL, (source_id,)
    ).fetchall()


def disconnect(conn, source_id):
    from pmtool import skill_runtime, source_keychain
    with _lock(conn, source_id):
        with db.write_tx(conn):
            row = _row(conn, source_id)
            content_kind = public(row)["content_kind"]
            runs = []
            if row["disconnected"] is None:
                conn.execute("UPDATE skill_sources SET config_json = NULL,"
                             " state = 'disconnected', disconnected = ? WHERE id = ?",
                             (db.now(), source_id))
                runs = _open_runs(conn, source_id)
                for run in runs:
                    skill_runtime.request_stop(conn, run, disconnect=True)
                _event(conn)
            source = dict(public(_row(conn, source_id)), content_kind=content_kind)
        removed = None
        if source["kind"] == "imap":
            try:
                backend = source_keychain.backend(conn)
            except source_keychain.Unavailable:
                pass
            else:
                try:
                    removed = backend.remove(source_id)
                except Exception:
                    removed = False
    for run in runs:
        try:
            skill_runtime.stop(conn, run["project"], run["id"])
        except KeyError:
            # The run can disappear if its project is deleted after revocation.
            continue
    return {"source": source, "stops_requested": len(runs), "credential_removed": removed}


def source_ids(values):
    if not isinstance(values, list) or len(values) > MAX_GRANTS:
        raise skills.Invalid("source_ids", "Choose up to four distinct sources.")
    ids = [skills._int("source_ids", value, 1, 2**63 - 1) for value in values]
    if len(set(ids)) != len(ids):
        raise skills.Invalid("source_ids", "Choose up to four distinct sources.")
    return sorted(ids)


def grants(conn, project, job_id):
    return [public(row) for row in conn.execute(
        "SELECT s.* FROM skill_job_sources g JOIN skill_sources s ON s.id = g.source_id"
        " WHERE g.project = ? AND g.job_id = ? ORDER BY s.id", (project, job_id))]


def check_grants(conn, fields, previous, *, explicit=True):
    check_definition(fields)
    for source_id in fields["source_ids"]:
        try:
            row = _row(conn, source_id)
        except KeyError:
            raise skills.Invalid("source_ids", UNKNOWN) from None
        if row["state"] == "disconnected" and explicit:
            raise skills.Conflict(DISCONNECTED)
        if source_id not in previous and row["state"] != "ready":
            raise skills.Conflict(access_message(row["name"]))


def write_grants(conn, project, job_id, ids):
    conn.execute("DELETE FROM skill_job_sources WHERE project = ? AND job_id = ?",
                 (project, job_id))
    conn.executemany("INSERT INTO skill_job_sources (project,job_id,source_id)"
                     " VALUES (?,?,?)", ((project, job_id, source_id) for source_id in ids))


def check_definition(fields):
    if not fields.get("source_ids"):
        return
    if fields["read_folders"] or fields["write_folders"]:
        raise skills.Invalid("source_ids", "Clear both folder lists to use sources.")
    commands = set(fields["commands"])
    if not commands <= SOURCE_COMMANDS or "skill done" not in commands:
        raise skills.Invalid("commands",
                             "Source jobs require skill done and may also use kb add and triage add.")


def access_message(name):
    return "Check access to %s in Settings → Sources." % name


def run_disabled_reason(job):
    if not job.get("source_ids"):
        if (job.get("builtin") or {}).get("key") == "stand-up":
            return "Choose a notes or mail source."
        return None
    for source in job.get("sources", ()):
        if source["state"] != "ready":
            return access_message(source["name"])
    return PROFILE_UNAVAILABLE


def snapshot_sources(job):
    return [{key: source[key] for key in ("id", "name", "kind")}
            for source in job.get("sources", ())]
