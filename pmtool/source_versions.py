"""Read the three pinned source files without following links."""

from contextlib import contextmanager
import hashlib
import json
import os
import re
import stat
from pathlib import Path

from pmtool import home, model_registry, skills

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
        digest = hashlib.sha256()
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
            # The same encoding and ordering as plugins.state.digest.
            digest.update(name.encode() + b"\0" + str(len(content)).encode() + b"\0" + content)
        return files, "sha256:" + digest.hexdigest()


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


def _object(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError
    return out


def _reaches_valid(value):
    return isinstance(value, list) and len(value) <= 8 and all(
        isinstance(item, str) and item.isprintable() and 0 < len(item.encode()) <= 120
        for item in value)


def manifest(files, name):
    from pmtool import skill_sources
    try:
        out = json.loads(files["source.json"], object_pairs_hook=_object)
        if not isinstance(out, dict) or out.keys() != {"name", "content", "secrets", "reaches"}:
            raise ValueError
        keys = out["secrets"]
        if out["name"] != name or out["content"] not in skill_sources.CONTENTS or not (
            isinstance(keys, list) and len(keys) <= 4 and all(
                isinstance(key, str) and SECRET_NAME.fullmatch(key) for key in keys
            ) and len(set(keys)) == len(keys) and _reaches_valid(out["reaches"])
        ):
            raise ValueError
        return out
    except (ValueError, RecursionError):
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


def folder_protocol(config):
    root = config["root"]
    template = Path(__file__).parent / "templates" / "sources" / "folder-protocol.md"
    if template.is_file():
        return template.read_text(encoding="utf-8").replace(
            "{{PATH}}", root).replace("{{DEVICE}}", str(config["device"])).replace(
            "{{INODE}}", str(config["inode"]))
    return (
        "## Input\nTop-level .md and .txt files in " + root + ", pinned by device and inode.\n\n"
        "## How it is reached\nRead-only, with no links, hidden files, subfolders or mount crossings.\n\n"
        "## One item\nFile name, modification time and UTF-8 text.\n\n"
        "## Records\nName without extension as title, modification time as date, normalized text.\n\n"
        "## Selection\nModification time in the window, newest first then name.\n\n"
        "## Never\nWrite, rename, delete or read other folders.\n\n"
        "## Secrets\nNone.\n\n## Failures\nFolder missing or moved.\n"
    )
