"""Read the three pinned source files without following links."""

from contextlib import contextmanager
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from pmtool import home, model_registry, skills, source_protocol, source_records

FILES = ("ingest.py", "protocol.md", "source.json")
LIMIT = 64 * 1024
SECRET_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")


def directory(conn):
    database = model_registry.db_file(conn)
    if database and not home.is_default_db(database):
        return Path(database).parent.resolve() / "sources"
    return Path(home.resolve().home).resolve() / "sources"


def _read_files(path):
    with _opened_dir(path) as fd:
        if set(os.listdir(fd)) != set(FILES):
            raise ValueError
        remaining = LIMIT
        files = {}
        for name in FILES:
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(handle, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError
                content = stream.read(remaining + 1)
            remaining -= len(content)
            if remaining < 0:
                raise ValueError
            files[name] = content.decode("utf-8")
        return files, digest_files({name: value.encode("utf-8") for name, value in files.items()})


def digest_files(files):
    """Use the same framing and path order as plugins.state.digest."""
    digest = hashlib.sha256()
    for name in FILES:
        content = files[name]
        digest.update(name.encode() + b"\0" + str(len(content)).encode() + b"\0" + content)
    return "sha256:" + digest.hexdigest()


@contextmanager
def _opened_dir(path):
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read(conn, name, version):
    try:
        return _read_files(directory(conn).absolute() / name / version)
    except (OSError, ValueError):
        raise skills.Conflict("The source version could not be read.") from None


def manifest(files, name):
    try:
        return source_protocol.parse_manifest(files["source.json"].encode("utf-8"), name=name)
    except source_records.SourceError:
        raise skills.Invalid("source.json", "The source manifest is invalid.") from None


def recorded_secret_names(conn, row):
    if row["kind"] != "program":
        return ()
    # Retain the names of retired keys, too, so removal can delete them.
    keys = set(json.loads(row["config_json"] or "{}").get("secrets", ()))
    for version in ("approved", "proposed"):
        if row[version + "_digest"] is None:
            continue
        try:
            files, digest = read(conn, row["name"], version)
            if digest == row[version + "_digest"]:
                keys.update(manifest(files, row["name"])["secrets"])
        except (skills.Conflict, skills.Invalid):
            continue
    return sorted(key for key in keys if isinstance(key, str) and SECRET_NAME.fullmatch(key))
