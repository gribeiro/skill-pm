"""Installation-wide source metadata and project-scoped saved-job grants."""

import contextlib
import fcntl
import json
import os
import re
import unicodedata
from pathlib import Path

from pmtool import db, model_registry, skills, source_folder, source_run
from pmtool import source_standup, source_versions

from pmtool.source_records import SourceError

KINDS = ("folder", "program")
CONTENTS = ("mail", "notes", "calendar", "other")
CHANGED = "skill_source_change"
UNKNOWN = "Unknown source."
REMOVED = "This source was removed."
PROFILE_UNAVAILABLE = "This model runner cannot read sources with tools disabled."
SOURCE_COMMANDS = frozenset(("kb add", "triage add", "skill done"))
MAX_SOURCES = 32
MAX_GRANTS = 4
NAME = re.compile(r"[a-z][a-z0-9-]{0,39}")


def check_name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise skills.Invalid("name", "Use a lowercase source name up to 40 characters.")
    return skills._identifier("name", value)


def _row(conn, source_id):
    skills._int("id", source_id, 1, 2**63 - 1)
    row = conn.execute("SELECT * FROM skill_sources WHERE id = ?", (source_id,)).fetchone()
    if row is None:
        raise KeyError(UNKNOWN)
    return row


def by_name(conn, name):
    row = conn.execute("SELECT * FROM skill_sources WHERE name = ? ORDER BY id DESC LIMIT 1",
                       (check_name(name),)).fetchone()
    if row is None:
        raise KeyError(UNKNOWN)
    return row


def changed_message(name):
    return "%s changed since it was approved. It needs a new approval." % name


def _approval(conn, row):
    return conn.execute(
        "SELECT approver, project, proposer_task, digest, python_version, acks_json, checks_json, created"
        " FROM skill_source_approvals WHERE source_id = ? AND digest = ?"
        " ORDER BY id DESC LIMIT 1", (row["id"], row["approved_digest"])).fetchone()


def _state(conn, row, approval):
    if not row["removed"] and row["kind"] == "program" and row["approved_digest"]:
        if approval is None or approval["python_version"] != source_run.interpreter_version():
            return "changed"
        try:
            _, digest = source_versions.read(conn, row["name"], "approved")
        except skills.Conflict:
            return "changed"
        if digest != row["approved_digest"]:
            return "changed"
    return row["state"]


def state(conn, row):
    approval = _approval(conn, row) if row["approved_digest"] else None
    return _state(conn, row, approval)


def _grant(conn, row, approval):
    out = {field: row[field] for field in
           ("id", "name", "kind", "content", "approved_digest", "paused")}
    return dict(out, state=_state(conn, row, approval))


def grant(conn, row):
    return _grant(conn, row, _approval(conn, row) if row["approved_digest"] else None)


def public(conn, row):
    approval = _approval(conn, row) if row["approved_digest"] else None
    out = _grant(conn, row, approval)
    out["paused"] = bool(out["paused"])
    out.update({field: row[field] for field in ("proposed_digest", "created", "removed")})
    out["checks"] = json.loads(row["checks_json"] or "null")
    out["last_try"] = json.loads(row["last_try_json"] or "null")
    out["approval"] = dict(approval) if approval else None
    if approval:
        for field in ("acks", "checks"):
            out["approval"][field] = json.loads(out["approval"].pop(field + "_json"))
    return out


def list_sources(conn):
    rows = conn.execute("SELECT * FROM skill_sources WHERE removed IS NULL ORDER BY name")
    return {"sources": [public(conn, row) for row in rows]}


def _version(conn, row, proposed):
    version = "proposed" if proposed else "approved"
    digest = row[version + "_digest"]
    if not digest:
        raise skills.Conflict("This source has no %s version." % version)
    try:
        files, actual = source_versions.read(conn, row["name"], version)
    except skills.Conflict:
        if proposed:
            raise
        raise skills.Conflict(changed_message(row["name"])) from None
    if digest != actual:
        reason = ("%s changed since it was proposed. Read it again." % row["name"]
                  if proposed else changed_message(row["name"]))
        raise skills.Conflict(reason)
    return files, digest


def status(conn, name):
    from pmtool import source_secrets

    row = by_name(conn, name)
    out = public(conn, row)
    keys = set()
    active_keys = set()
    if row["kind"] == "program" and not row["removed"]:
        for proposed in (False, True):
            version = "proposed" if proposed else "approved"
            if row[version + "_digest"]:
                try:
                    files, _ = _version(conn, row, proposed)
                    declared = source_versions.manifest(files, name)["secrets"]
                    keys.update(declared)
                    if not proposed or not row["approved_digest"]:
                        active_keys.update(declared)
                except (skills.Conflict, skills.Invalid):
                    if not proposed or not row["approved_digest"]:
                        out["state"] = "changed"
    out["secrets"] = dict.fromkeys(sorted(keys), False)
    if keys:
        try:
            out["secrets"] = source_secrets.status(model_registry.db_file(conn), name, sorted(keys))
        except (OSError, ValueError):
            raise skills.Conflict("Could not check the source secrets.") from None
        if out["state"] != "changed":
            if any(not out["secrets"][key] for key in active_keys):
                out["state"] = "needs_secret"
            elif out["state"] == "needs_secret":
                out["state"] = "ready" if row["approved_digest"] else "proposed"
    return out


def show(conn, name, *, proposed=False):
    from pmtool import source_review
    row = by_name(conn, name)
    if row["removed"]:
        raise skills.Conflict(REMOVED)
    if row["kind"] == "folder":
        if proposed:
            raise skills.Conflict("This source has no proposed version.")
        protocol = source_folder.protocol_text(json.loads(row["config_json"]))
        return dict(protocol=protocol, checks=None, listing=[], digest=None, code=None)
    files, digest = _version(conn, row, proposed or not row["approved_digest"])
    manifest = source_versions.manifest(files, name)
    protocol, code = files["protocol.md"], files["ingest.py"]
    return dict(protocol=protocol, checks=json.loads(row["checks_json"] or "null"),
                listing=source_review.listing(code, protocol, manifest["reaches"]),
                digest=digest, code=code)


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
    return source_folder.identity(root)


def _event(conn):
    db.log_event(conn, "", CHANGED, None, {})


def add_folder(conn, name, root, *, content):
    name = check_name(name)
    if content not in CONTENTS:
        raise skills.Invalid("content", "Choose mail, notes, calendar or other.")
    if not isinstance(root, str) or any(
            unicodedata.category(char) == "Cc" or char in "\u2028\u2029"
            for char in root):
        raise skills.Invalid("path", "Choose an absolute folder path.")
    root = skills._identifier("path", skills._text("path", root, 1, 1024))
    if not os.path.isabs(root):
        raise skills.Invalid("path", "Choose an absolute folder path.")
    try:
        config = _folder_identity(conn, root)
    except (OSError, SourceError):
        raise skills.Invalid("path", "The selected folder could not be opened.") from None
    with lock_name(conn, name), db.write_tx(conn):
        existing = conn.execute(
            "SELECT removed,config_json FROM skill_sources WHERE name = ? ORDER BY id DESC LIMIT 1",
            (name,)).fetchone()
        if existing:
            if existing["removed"] is None:
                raise skills.Conflict("A source already uses this name.")
            if existing["config_json"] is not None:
                raise skills.Conflict("Remove the previous source again to finish deleting its secrets.")
        if conn.execute("SELECT count(*) FROM skill_sources WHERE removed IS NULL"
                        ).fetchone()[0] >= MAX_SOURCES:
            raise skills.Conflict("Add up to 32 sources.")
        source_id = conn.execute(
            "INSERT INTO skill_sources (kind,name,content,config_json,state,created)"
            " VALUES ('folder',?,?,?,'ready',?)",
            (name, content, skills.encode(config), db.now())).lastrowid
        _event(conn)
        return {"source": public(conn, _row(conn, source_id))}


def _lock(conn, source_id):
    return lock_name(conn, _row(conn, source_id)["name"])


@contextlib.contextmanager
def lock_name(conn, name):
    """Serialize version and credential changes for a name, including reuse."""
    from pmtool import model_registry
    check_name(name)
    path = Path(model_registry.db_file(conn) or db.db_path())
    locks = path.parent / (path.name + ".source-locks")
    locks.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(locks / name, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _open_runs(conn, source_id):
    # A grant cannot change while its job has an open run. The run snapshot
    # also carries the source IDs for the read/delivery/settlement guards.
    return conn.execute(
        "SELECT r.* FROM skill_runs r JOIN skill_job_sources g"
        " ON r.project = g.project AND r.job_id = g.job_id"
        " WHERE g.source_id = ? AND r.state IN " + skills.OPEN_SQL, (source_id,)
    ).fetchall()


def _change_availability(conn, name, *, paused=False, remove=False):
    from pmtool import skill_runtime, source_secrets

    source_id = by_name(conn, name)["id"]
    with _lock(conn, source_id):
        row = by_name(conn, name)
        if row["id"] != source_id:
            raise skills.Conflict("The source has changed. Try again.")
        if row["removed"] and not remove:
            raise skills.Conflict(REMOVED)
        keys = (source_versions.recorded_secret_names(conn, row)
                if remove and (not row["removed"] or row["config_json"] is not None) else ())
        runs = []
        with db.write_tx(conn):
            if remove and not row["removed"]:
                conn.execute("UPDATE skill_sources SET config_json = ?, state = 'removed',"
                             " removed = ?, paused = 0 WHERE id = ?",
                             (skills.encode({"secrets": keys}) if keys else None, db.now(), source_id))
            elif not remove and row["paused"] != paused:
                conn.execute("UPDATE skill_sources SET paused = ? WHERE id = ?", (paused, source_id))
            if remove or paused:
                runs = _open_runs(conn, source_id)
                for run in runs:
                    skill_runtime.request_stop(conn, run, disconnect=True)
            if (remove and not row["removed"]) or (not remove and row["paused"] != paused):
                _event(conn)
            source = public(conn, _row(conn, source_id))
        cleanup_error = False
        if keys:
            try:
                source_secrets.remove(model_registry.db_file(conn), name, keys)
            except (OSError, ValueError):
                cleanup_error = True
            else:
                with db.write_tx(conn):
                    conn.execute("UPDATE skill_sources SET config_json = NULL WHERE id = ?", (source_id,))
    for run in runs:
        try:
            skill_runtime.stop(conn, run["project"], run["id"])
        except KeyError:
            # Its project may have been deleted after revocation.
            continue
    if cleanup_error:
        raise skills.Conflict("Could not remove the source secrets. Remove again to retry.")
    return {"source": source, "stops_requested": len(runs)}


def pause(conn, name):
    return _change_availability(conn, name, paused=True)


def resume(conn, name):
    return _change_availability(conn, name)


def remove(conn, name):
    return _change_availability(conn, name, remove=True)


def source_ids(values):
    if not isinstance(values, list) or len(values) > MAX_GRANTS:
        raise skills.Invalid("source_ids", "Choose up to four distinct sources.")
    ids = [skills._int("source_ids", value, 1, 2**63 - 1) for value in values]
    if len(set(ids)) != len(ids):
        raise skills.Invalid("source_ids", "Choose up to four distinct sources.")
    return sorted(ids)


def grants(conn, project, job_id):
    return [grant(conn, row) for row in conn.execute(
        "SELECT s.* FROM skill_job_sources g JOIN skill_sources s ON s.id = g.source_id"
        " WHERE g.project = ? AND g.job_id = ? ORDER BY s.id", (project, job_id))]


def check_grants(conn, fields, previous, *, explicit=True):
    check_definition(fields)
    for source_id in fields["source_ids"]:
        try:
            row = _row(conn, source_id)
        except KeyError:
            raise skills.Invalid("source_ids", UNKNOWN) from None
        if row["state"] == "removed" and explicit:
            raise skills.Conflict(REMOVED)
        if source_id not in previous and (state(conn, row) != "ready" or row["paused"]):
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


def run_disabled_reason(job, *, check_profile=True, choice=None):
    selected = job.get("sources", ())
    if (job.get("builtin") or {}).get("key") == source_standup.KEY:
        if len(selected) > 1:
            return source_standup.ONE_SOURCE
        if not selected or selected[0]["content"] not in ("notes", "mail"):
            return source_standup.CHOOSE_SOURCE
    if not job.get("source_ids"):
        return None
    for source in selected:
        if source.get("paused"):
            return "%s is paused." % source["name"]
        if source["state"] == "changed":
            return changed_message(source["name"])
        if source["state"] != "ready":
            return access_message(source["name"])
    if check_profile:
        from pmtool import skill_source_profiles
        if not skill_source_profiles.candidates(choice):
            return PROFILE_UNAVAILABLE
    return None


def snapshot_sources(job):
    return [{key: source[key] for key in ("id", "name", "kind", "content", "approved_digest")}
            for source in job.get("sources", ())]
