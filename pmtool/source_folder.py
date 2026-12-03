"""Fetch and map a pinned folder of top-level Markdown and text files."""
from contextlib import contextmanager
import codecs
import datetime as dt
import heapq
import os
from pathlib import Path
import stat
import sys
import time
import unicodedata

from pmtool import home, paths, source_protocol, source_run
from pmtool import source_records as wire

FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
TEMPLATE = Path(__file__).with_name("templates") / "sources" / "folder-protocol.md"


def _fold(value):
    return unicodedata.normalize("NFC", value).casefold()


def _protected_parts():
    user = home.user_home()
    candidates = [*home.homes(), home.pm_home(), paths.state_dir(),
                  os.path.join(user, ".claude"), os.path.join(user, ".codex"),
                  home.db_path(), os.path.join(os.path.dirname(home.db_path()),
                                               "source-secrets.json")]
    candidates.extend(os.environ[k] for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME")
                      if os.environ.get(k))
    paths_to_check = {os.path.abspath(os.path.expanduser(path)) for path in candidates}
    paths_to_check |= {os.path.realpath(path) for path in paths_to_check}
    return [_fold(path).split("/")[1:] for path in paths_to_check]


def _remaining(deadline):
    if deadline is not None and time.monotonic() >= deadline:
        raise wire.SourceError("timed_out")


def _mount_id(fd):
    """On Linux a bind mount can share the parent's device number."""
    if not sys.platform.startswith("linux"):
        return None
    with open("/proc/self/fdinfo/%d" % fd, "rb") as info:
        for line in info.read(4096).splitlines():
            if line.startswith(b"mnt_id:"):
                return int(line.split(b":", 1)[1])
    raise OSError("mount id unavailable")


@contextmanager
def _root(config, deadline):
    path = config.get("root")
    if not wire.identifier(path, 1024) or not path.startswith("/"):
        raise wire.SourceError("folder_missing")
    parts = path.split("/")[1:]
    if any(not part or part.startswith(".") for part in parts):
        raise wire.SourceError("folder_missing")
    names = [_fold(name) for name in parts]
    try:
        if any(names[:len(denied)] == denied for denied in _protected_parts()):
            raise wire.SourceError("folder_missing")
        fd = os.open("/", FLAGS | os.O_DIRECTORY)
        try:
            device, mount = os.fstat(fd).st_dev, _mount_id(fd)
            for part in parts:
                _remaining(deadline)
                child = os.open(part, FLAGS | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
                if os.fstat(fd).st_dev != device or _mount_id(fd) != mount:
                    raise wire.SourceError("folder_moved")
            info = os.fstat(fd)
            if "device" in config and (info.st_dev, info.st_ino) != (config["device"],
                                                                   config["inode"]):
                raise wire.SourceError("folder_moved")
            yield fd, info, mount
        finally:
            os.close(fd)
    except OSError:
        raise wire.SourceError("folder_missing") from None


def identity(path, *, deadline=None):
    """Open the selected root read-only and capture its device and inode."""
    config = {"root": os.fspath(path)}
    with _root(config, deadline) as (_, info, _mount):
        return dict(config, device=info.st_dev, inode=info.st_ino)


def protocol_text(config):
    return TEMPLATE.read_text(encoding="utf-8").replace(
        "{{DEVICE}}", str(config["device"])).replace("{{INODE}}", str(config["inode"])).replace(
        "{{PATH}}", config["root"])


def _plain(info, root):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_dev == root.st_dev


def _metadata(fd, root, since, until, deadline, counts):
    with os.scandir(fd) as entries:
        for entry in entries:
            _remaining(deadline)
            name = entry.name
            if name.startswith(".") or not name.lower().endswith((".md", ".txt")):
                continue
            info = entry.stat(follow_symlinks=False)
            at = dt.datetime.fromtimestamp(info.st_mtime, wire.UTC)
            if not since <= at < until:
                continue
            if not _plain(info, root) or not wire.identifier(name, 256):
                counts["omitted"] += 1
                continue
            counts["candidates"] += 1
            yield at, name, info


def _body(fd, name, root, mount, expected, deadline):
    _remaining(deadline)
    leaf = os.open(name, FLAGS, dir_fd=fd)
    try:
        info = os.fstat(leaf)
        if (not _plain(info, root) or not os.path.samestat(info, expected)
                or _mount_id(leaf) != mount):
            raise wire.SourceError("folder_moved")
        if (info.st_mtime_ns, info.st_size) != (expected.st_mtime_ns, expected.st_size):
            raise wire.SourceError("folder_moved")
        raw = bytearray()
        while len(raw) <= wire.TEXT:
            _remaining(deadline)
            chunk = os.read(leaf, wire.TEXT + 1 - len(raw))
            if not chunk:
                break
            raw.extend(chunk)
        after = os.fstat(leaf)
        if (info.st_mtime_ns, info.st_size, info.st_nlink) != (
                after.st_mtime_ns, after.st_size, after.st_nlink):
            raise wire.SourceError("folder_moved")
    finally:
        os.close(leaf)
    clipped = len(raw) > wire.TEXT
    try:
        body = codecs.getincrementaldecoder("utf-8")().decode(raw[:wire.TEXT],
                                                              final=not clipped)
    except UnicodeError:
        return None, False
    return body, clipped


def _normalize(value):
    return unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))


def fetch(config, since, until, *, deadline=None):
    """Return ordered raw items and counts. Read at most 200 bounded bodies."""
    since, until = wire.window(since, until)
    cap = time.monotonic() + source_run.FETCH_SECONDS
    deadline = cap if deadline is None else min(deadline, cap)
    if type(config.get("device")) is not int or type(config.get("inode")) is not int:
        raise wire.SourceError("folder_missing")
    counts = {"omitted": 0, "clipped": 0, "candidates": 0}
    items = []
    size = len(b'{"items":[]}')
    with _root(config, deadline) as (fd, root, mount):
        rows = _metadata(fd, root, since, until, deadline, counts)
        newest = heapq.nsmallest(wire.MAX_ITEMS, rows,
                                 key=lambda row: (until - row[0], row[1]))
        counts["omitted"] += counts.pop("candidates") - len(newest)
        for index, (at, name, info) in enumerate(newest):
            body, clipped = _body(fd, name, root, mount, info, deadline)
            title = _normalize(name.rsplit(".", 1)[0])
            normalized = None if body is None else _normalize(body)
            if normalized is None or not title or wire.controls(normalized, "\n\t"):
                counts["omitted"] += 1
                continue
            item = {"name": name, "mtime": at.isoformat(timespec="microseconds").replace(
                "+00:00", "Z"), "text": body}
            size += len(wire.encode(item)) + bool(items)
            if size > wire.STDOUT_BYTES:
                counts["omitted"] += len(newest) - index
                break
            counts["clipped"] += bool(clipped or wire.clip(title, wire.TITLE) != title
                                      or wire.clip(normalized, wire.TEXT) != normalized)
            items.append(item)
    items = sorted(items, key=lambda row: (row["mtime"], row["name"]))
    return items, counts


def map_items(items, since, until, *, max_records=wire.MAX_RECORDS):
    since, until = wire.window(since, until)
    records = []
    for item in items:
        at = wire.instant(item["mtime"])
        if since <= at < until:
            records.append({"from": item["name"],
                            "title": wire.clip(_normalize(item["name"].rsplit(".", 1)[0]),
                                               wire.TITLE),
                            "at": wire.iso(at),
                            "text": wire.clip(_normalize(item["text"]), wire.TEXT)})
    return wire.validate_records(wire.order_by_time(records)[:max_records], limit=max_records)


def run(config, since, until, *, limit=5, budget=wire.PAYLOAD, deadline=None):
    """Run the shipped fetch and deterministic map under the folder protocol."""
    items, counts = fetch(config, since, until, deadline=deadline)
    protocol = source_protocol.parse(protocol_text(config), {"secrets": []})
    wire.validate_items(items, protocol)
    records = map_items(items, since, until)
    repeated = map_items(items, since, until)
    if wire.encode(records) != wire.encode(repeated):
        raise wire.SourceError("not_deterministic")
    counts["omitted"] += len(items) - len(records)
    return wire.pack(records, since, until, limit=limit, budget=budget, **counts)
