"""Propose, verify and pin generic source programs."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from pmtool import db, hosts, model_registry, pm_gate, skill_sources, skills
from pmtool import source_checks, source_live, source_protocol, source_review, source_run
from pmtool import source_records as wire, source_secrets, source_versions

DIGEST = re.compile(r"(?:sha256:)?[0-9a-f]{12,64}")
NO_PROPOSAL = "This source has no proposed version."


class CheckFailed(skills.Conflict):
    def __init__(self, name, error):
        self.error = error
        self.name = name
        if error.reason == "input_changed":
            message = self.changed_input()
        else:
            message = str(error)
        super().__init__(message)

    def changed_input(self, locator=None):
        where = " (record %s)" % locator if locator else ""
        return "%s's input changed between two reads%s. Try again when it is quiet." % (
            self.name, where)


def _actor():
    actor = hosts.detect()
    if actor["role"] != "host":
        return actor["role"]
    if hosts.names_parent():
        return "subagent"
    session = actor["session"]
    if not session:
        return "host"
    return "session:" + hashlib.sha256(
        (actor["host"] + "\0" + session).encode()).hexdigest()


def _validate_request(digest, acks):
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise skills.Invalid("digest", "Use the digest from the proposal.")
    if not isinstance(acks, list) or any(type(n) is not int or not 0 < n <= 65536 for n in acks):
        raise skills.Invalid("acks", "Use the review flag numbers.")
    if len(acks) != len(set(acks)):
        raise skills.Invalid("acks", "Use distinct review flag numbers.")


def _changed_during_review(name):
    return skills.Conflict("%s changed after it was read. Read it again." % name)


def _review(version):
    return source_review.listing(version.files["ingest.py"].decode(),
                                 version.files["protocol.md"].decode(),
                                 version.manifest["reaches"])


def _flag(item):
    detail = item["detail"]
    action = item["flag"]
    # Call names are safe here. Paths and literals stay in the review listing.
    if detail and action != "path literal":
        action += " (%s)" % detail
    return "line %d %s" % (item["line"], action)


def _no_hard_flags(listing):
    hard = next((item for item in listing if item["level"] == "hard"), None)
    if hard:
        raise skills.Conflict("Approval blocked: %s." % _flag(hard))


def _acknowledgements(listing, acks):
    required = [item for item in listing if item["level"] == "ack"]
    for item in required:
        if item["n"] not in acks:
            raise skills.Conflict("Acknowledge flag %d: %s." % (item["n"], _flag(item)))
    if set(acks) != {item["n"] for item in required}:
        raise skills.Invalid("acks", "Use the review flag numbers.")
    return [{key: item[key] for key in ("n", "line", "flag")} for item in required]


def _parent(conn, name):
    root = source_versions.directory(conn).absolute()
    root.mkdir(mode=0o700, exist_ok=True)
    with source_versions._opened_dir(root) as fd:
        try:
            os.mkdir(name, mode=0o700, dir_fd=fd)
        except FileExistsError:
            pass
    parent = root / name
    with source_versions._opened_dir(parent):
        return parent


def _stage(version, directory):
    directory.mkdir(mode=0o700)
    for name, data in version.files.items():
        file = directory / name
        file.write_bytes(data)
        file.chmod(0o400)
    directory.chmod(0o500)
    return replace(version, folder=directory)


def _writable(directory):
    try:
        with source_versions._opened_dir(directory) as fd:
            os.fchmod(fd, 0o700)
    except OSError:
        pass


@contextmanager
def _staging(parent, label, version):
    with tempfile.TemporaryDirectory(dir=parent, prefix="version-") as temporary:
        root = Path(temporary)
        candidate = root / (label + ".new")
        try:
            yield _stage(version, candidate), root / "previous"
        finally:
            _writable(candidate)
            _writable(root / "previous")


def _move(source, destination):
    # Renaming a directory to a different parent changes its ".." entry.
    # macOS requires the directory itself to be writable for that move.
    info = source.lstat()
    if not stat.S_ISDIR(info.st_mode):
        source.rename(destination)
        return
    with source_versions._opened_dir(source) as fd:
        os.fchmod(fd, 0o700)
        try:
            source.rename(destination)
        finally:
            os.fchmod(fd, stat.S_IMODE(info.st_mode))


@contextmanager
def _install(candidate, destination, previous):
    """Restore the preceding directory if the metadata transaction fails."""
    exists = os.path.lexists(destination)
    installed = False
    if exists:
        _move(destination, previous)
    try:
        _move(candidate, destination)
        installed = True
        yield
    except BaseException:
        if installed:
            _move(destination, candidate)
        if exists:
            _move(previous, destination)
        raise


def _find(conn, name):
    try:
        return skill_sources.by_name(conn, name)
    except KeyError:
        return None


def _sample(conn, version, *, name):
    try:
        return source_checks.check_sample(version, pm_home=source_versions.directory(conn).parent)
    except wire.SourceError as err:
        raise CheckFailed(name, err) from None


def _read_candidate(path, name, *, author_folder=False):
    try:
        return source_protocol.load_version(path, name=name, author_folder=author_folder)
    except wire.SourceError as err:
        raise CheckFailed(name, err) from None


def _same_version(path, digest, name):
    try:
        _, actual = source_versions._read_files(path)
    except (OSError, ValueError):
        raise _changed_during_review(name) from None
    if actual != digest:
        raise _changed_during_review(name)


def propose(conn, name, folder, *, project):
    name = skill_sources.check_name(name)
    if project:
        project = skills._identifier("project", project)
    proposer = _actor()
    task = db._clean_slug(os.environ["PM_WORKER_TASK"]) if proposer == "worker" else None
    version = _read_candidate(folder, name, author_folder=True)
    listing = _review(version)
    _no_hard_flags(listing)
    digest = source_versions.digest_files(version.files)
    with skill_sources.lock_name(conn, name):
        row = _find(conn, name)
        if row and not row["removed"] and row["kind"] != "program":
            raise skills.Conflict("A source already uses this name.")
        if row and row["removed"] and row["config_json"] is not None:
            raise skills.Conflict("Remove the previous source again to finish deleting its secrets.")
        retired = source_versions.recorded_secret_names(conn, row) if row and not row["removed"] else ()
        parent = _parent(conn, name)
        with _staging(parent, "proposed", version) as (candidate, previous):
            checks = _sample(conn, candidate, name=name)
            _same_version(candidate.folder, digest, name)
            with _install(candidate.folder, parent / "proposed", previous), db.write_tx(conn):
                if not row or row["removed"]:
                    if conn.execute("SELECT count(*) FROM skill_sources WHERE removed IS NULL"
                                    ).fetchone()[0] >= skill_sources.MAX_SOURCES:
                        raise skills.Conflict("Add up to 32 sources.")
                    source_id = conn.execute(
                        "INSERT INTO skill_sources(kind,name,content,state,created)"
                        " VALUES ('program',?,?,'proposed',?)",
                        (name, version.manifest["content"], db.now())).lastrowid
                else:
                    source_id = row["id"]
                keys = sorted(set(retired).union(version.protocol.secrets))
                conn.execute(
                    "UPDATE skill_sources SET proposed_digest=?,proposal_project=?,proposer_task=?,"
                    " proposer=?,checks_json=?,config_json=?,"
                    " content=CASE WHEN approved_digest IS NULL THEN ? ELSE content END,"
                    " state=CASE WHEN approved_digest IS NULL THEN 'proposed' ELSE state END"
                    " WHERE id=?",
                    (digest, project, task, proposer, skills.encode(checks),
                     skills.encode({"secrets": keys}), version.manifest["content"], source_id))
                skill_sources._event(conn)
                source = skill_sources.public(conn, skill_sources._row(conn, source_id))
    return dict(source=source, digest=digest, checks=checks, listing=listing)


def _approver(conn, row, approver):
    if approver == "user":   # The local board's user route.
        return approver
    project = row["proposal_project"]
    role = pm_gate.require_source_pm(conn, project=project or "",
                                     refusal=pm_gate.SOURCE_APPROVE_ONLY_TEXT)
    if role == "pm" and row["proposer"] == _actor():
        raise pm_gate.Refused(pm_gate.SOURCE_APPROVE_ONLY_TEXT)
    return role


def _window():
    until = datetime.now(wire.UTC)
    return until - timedelta(days=7), until


def _secrets(conn, name, version):
    try:
        return source_secrets.resolve(model_registry.db_file(conn), name, version.protocol.secrets)
    except source_secrets.MissingSecret:
        raise
    except (OSError, ValueError):
        raise skills.Conflict("Could not read the source secrets.") from None


def _read_live(conn, name, window, **kwargs):
    try:
        return source_live.compare(*window, **kwargs,
                                   pm_home=source_versions.directory(conn).parent)
    except wire.SourceError as err:
        raise CheckFailed(name, err) from None


def _record(conn, row, version, digest, role, acknowledgements, checks):
    source_id = row["id"]
    conn.execute(
        "INSERT INTO skill_source_approvals"
        " (source_id,digest,python_version,approver,project,proposer_task,acks_json,checks_json,created)"
        " VALUES (?,?,?,?,?,?,?,?,?)", (source_id, digest, source_run.interpreter_version(),
                                       role, row["proposal_project"] or "", row["proposer_task"],
                                       skills.encode(acknowledgements), skills.encode(checks), db.now()))
    conn.execute("UPDATE skill_sources SET approved_digest=?,content=?,state='ready',"
                 " last_try_json=NULL WHERE id=?", (digest, version.manifest["content"], source_id))
    if row["approved_digest"] != digest:
        from pmtool import skill_schedules
        skill_schedules.source_changed(conn, source_id)
    db.log_event(conn, "", skill_sources.CHANGED, None,
                 {"action": "approved", "name": row["name"], "digest": digest, "approver": role})


def approve(conn, name, digest, *, acks, approver=None):
    window = _window()
    if approver is None:
        pm_gate.require_source_pm(conn, refusal=pm_gate.SOURCE_APPROVE_ONLY_TEXT)
    _validate_request(digest, acks)
    with skill_sources.lock_name(conn, name):
        row = skill_sources.by_name(conn, name)
        role = _approver(conn, row, approver)
        if row["removed"]:
            raise skills.Conflict(skill_sources.REMOVED)
        expected = row["proposed_digest"]
        if not expected:
            raise skills.Conflict(NO_PROPOSAL)
        if not expected.removeprefix("sha256:").startswith(digest.removeprefix("sha256:")):
            raise _changed_during_review(name)
        proposed = source_versions.directory(conn).absolute() / name / "proposed"
        _same_version(proposed, expected, name)
        if row["approved_digest"] == expected and skill_sources.state(conn, row) == "ready":
            raise skills.Conflict("This version is already approved.")
        version = _read_candidate(proposed, name)
        with _staging(proposed.parent, "approved", version) as (candidate, previous):
            _same_version(candidate.folder, expected, name)
            listing = _review(candidate)
            _no_hard_flags(listing)
            sample = _sample(conn, candidate, name=name)
            acknowledgements = _acknowledgements(listing, acks)
            try:
                secrets = _secrets(conn, name, candidate)
            except source_secrets.MissingSecret as err:
                if not row["approved_digest"]:
                    with db.write_tx(conn):
                        conn.execute("UPDATE skill_sources SET state='needs_secret' WHERE id=?",
                                     (row["id"],))
                        skill_sources._event(conn)
                raise skills.Conflict(str(err)) from None
            counts, records = _read_live(conn, name, window, version=candidate, secrets=secrets)
            _same_version(proposed, expected, name)
            _same_version(candidate.folder, expected, name)
            checks = dict(sample, live_identical=True, items=counts["items"], records=counts["records"])
            with _install(candidate.folder, proposed.parent / "approved", previous), db.write_tx(conn):
                current = skill_sources.by_name(conn, name)
                if tuple(current) != tuple(row):
                    raise _changed_during_review(name)
                _approver(conn, current, approver)
                _same_version(proposed.parent / "approved", expected, name)
                _record(conn, row, candidate, expected, role, acknowledgements, checks)
                source = skill_sources.public(conn, skill_sources._row(conn, row["id"]))
    return dict(source=source, counts=counts), records


def try_source(conn, name):
    window = _window()
    with skill_sources.lock_name(conn, name):
        row = skill_sources.by_name(conn, name)
        if row["removed"]:
            raise skills.Conflict(skill_sources.REMOVED)
        if row["paused"]:
            raise skills.Conflict("%s is paused." % name)
        if row["kind"] == "program" and not row["approved_digest"]:
            raise skills.Conflict("This source has no approved version.")
        try:
            if row["kind"] == "program":
                path = source_versions.directory(conn).absolute() / name / "approved"
                if skill_sources.state(conn, row) == "changed":
                    raise skills.Conflict(skill_sources.changed_message(name))
                version = _read_candidate(path, name)
                if source_versions.digest_files(version.files) != row["approved_digest"]:
                    raise skills.Conflict(skill_sources.changed_message(name))
                secrets = _secrets(conn, name, version)
                counts, records = _read_live(conn, name, window, version=version, secrets=secrets)
                if skill_sources.state(conn, row) == "changed":
                    raise skills.Conflict(skill_sources.changed_message(name))
            else:
                counts, records = _read_live(conn, name, window, config=json.loads(row["config_json"]))
        except (skills.Conflict, source_secrets.MissingSecret) as err:
            state = skill_sources.state(conn, row)
            if state != "changed":
                state = "needs_secret" if isinstance(err, source_secrets.MissingSecret) else "failed"
            reason = err.error.reason if isinstance(err, CheckFailed) else str(err)
            _save_try(conn, row, state, {"reason": reason})
            raise
        _save_try(conn, row, "ready", counts)
    return counts, records


def _save_try(conn, row, state, data):
    with db.write_tx(conn):
        conn.execute("UPDATE skill_sources SET state=?,last_try_json=? WHERE id=?",
                     (state, skills.encode(data), row["id"]))
        skill_sources._event(conn)
