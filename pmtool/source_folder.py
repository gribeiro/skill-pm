"""Read one pinned folder, using only descriptor-relative read-only opens."""
from contextlib import contextmanager
import codecs
import datetime as dt
import os
import stat
import sys
import unicodedata

from pmtool import home, paths
from pmtool.source_readers import (
    METADATA, TEXT, UTC, SourceError, identifier, matches, order_by_time, pack, remaining,
)


FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _fold_path(value):
    return unicodedata.normalize("NFC", value).casefold()


def _protected_parts():
    user = home.user_home()
    candidates = [*home.homes(), paths.state_dir(), os.path.join(user, ".claude"),
                  os.path.join(user, ".codex")]
    candidates.extend(os.environ[k] for k in ("PM_HOME", "CLAUDE_CONFIG_DIR",
                                             "CODEX_HOME") if os.environ.get(k))
    if os.environ.get("PM_DB"):
        candidates.append(os.environ["PM_DB"])
    absolute = {os.path.abspath(os.path.expanduser(path)) for path in candidates}
    absolute |= {os.path.realpath(path) for path in absolute}
    return [_fold_path(path).split("/")[1:] for path in absolute]


@contextmanager
def _root(config, deadline):
    parts = config["root"].split("/")
    if parts[0] or any(not part or part.startswith(".") for part in parts[1:]):
        raise SourceError()
    names = [_fold_path(name) for name in parts[1:]]
    try:
        if any(names[:len(path)] == path for path in _protected_parts()):
            raise SourceError()
        fd = os.open("/", FLAGS | os.O_DIRECTORY)
        try:
            for part in parts[1:]:
                remaining(deadline)
                child = os.open(part, FLAGS | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
            info = os.fstat(fd)
            if "device" in config and (info.st_dev, info.st_ino) != (config["device"], config["inode"]):
                raise SourceError()
            yield fd, info
        finally:
            os.close(fd)
    except (OSError, ValueError) as exc:
        if isinstance(exc, SourceError):
            raise
        raise SourceError() from None


def check(_kind, config, deadline, **_):
    with _root(config, deadline) as (_, info):
        return dict(config, device=info.st_dev, inode=info.st_ino)


def _plain(info, root):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_dev == root.st_dev


def _metadata(fd, root, start, end, title_filter, deadline):
    rows = []
    omitted = 0
    with os.scandir(fd) as entries:
        for index, entry in enumerate(entries):
            remaining(deadline)
            if index == METADATA:
                return rows, omitted + 1, True
            name = entry.name
            if not name.lower().endswith((".md", ".txt")) or name.startswith("."):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
                at = dt.datetime.fromtimestamp(info.st_mtime, UTC)
            except (OSError, ValueError, OverflowError):
                raise SourceError() from None
            if not (start <= at < end and matches(name, title_filter)):
                continue
            if not _plain(info, root) or not identifier(name, 256):
                omitted += 1
                continue
            rows.append(({"locator": name, "title": name, "at": at}, info))
    return rows, omitted, False


def _mount_id(fd):
    """On Linux, also catch bind mounts that share their parent's st_dev."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        with open("/proc/self/fdinfo/%d" % fd, "rb") as info:
            for line in info.read(4096).splitlines():
                if line.startswith(b"mnt_id:"):
                    return int(line.split(b":", 1)[1])
    except (OSError, ValueError):
        pass
    raise SourceError()


def _body(fd, name, root, mount, expected, deadline):
    remaining(deadline)
    try:
        leaf = os.open(name, FLAGS, dir_fd=fd)
        try:
            info = os.fstat(leaf)
            if (not _plain(info, root) or not os.path.samestat(info, expected)
                    or _mount_id(leaf) != mount):
                raise SourceError()
            if (info.st_mtime_ns, info.st_size) != (expected.st_mtime_ns, expected.st_size):
                raise SourceError()
            raw = bytearray()
            while len(raw) <= TEXT:
                remaining(deadline)
                chunk = os.read(leaf, TEXT + 1 - len(raw))
                if not chunk:
                    break
                raw.extend(chunk)
            after = os.fstat(leaf)
            if (info.st_mtime_ns, info.st_size, info.st_nlink) != (
                    after.st_mtime_ns, after.st_size, after.st_nlink):
                raise SourceError()
        finally:
            os.close(leaf)
    except OSError:
        raise SourceError() from None
    try:
        clipped = len(raw) > TEXT
        body = codecs.getincrementaldecoder("utf-8")().decode(raw[:TEXT], final=not clipped)
    except UnicodeError:
        return None, False
    if any(ord(c) < 32 and c not in "\n\t\r" for c in body):
        return None, False
    return body, clipped


def collect(_kind, config, start, end, title_filter, limit, deadline, **_):
    records = []
    clipped = False
    with _root(config, deadline) as (fd, root):
        mount = _mount_id(fd)
        candidates, omitted, incomplete = _metadata(fd, root, start, end, title_filter, deadline)
        if incomplete and title_filter is not None:
            raise SourceError()
        info_by_name = {row["locator"]: info for row, info in candidates}
        for index, row in enumerate(order_by_time(row for row, _ in candidates)):
            if len(records) == limit:
                omitted += len(candidates) - index
                break
            name = row["locator"]
            body, truncated = _body(fd, name, root, mount, info_by_name[name], deadline)
            if body is None:
                omitted += 1
                continue
            clipped |= truncated
            records.append(dict(row, text=body))
    return pack(records, omitted, incomplete, limit, title_filter, clipped=clipped)
