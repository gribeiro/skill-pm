"""Shared read-only interface for Settings and supervised source runs.

Pass the stored kind and config separately. check returns the checked config
(with a folder's identity on first Connect). SourceError carries the normalized
Settings state. collect returns records, omitted and limited. Caller deadlines
are absolute time.monotonic() values.
"""
import datetime as dt
import io
import json
import os
import re
import selectors
import subprocess
import time

from pmtool import text_mask

WIRE = 64 * 1024
PAYLOAD = 32 * 1024
METADATA = 200
TEXT = 4096
TITLE = 240
UTC = dt.timezone.utc
UNAVAILABLE = "A source could not be read."
AUTOMATION = "Check access from the terminal that starts the board."
PASSWORD = "Check the IMAP app password."
STAND_UP = re.compile(r"\b(?:stand-up|stand up|standup)\b")
TIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,6}))?(?:Z|\+00:00)", re.ASCII)
CONFIG = {
    "folder": {"root": 1024}, "imap": {"host": 253, "account": 128, "mailbox": 128},
    "apple_notes": {"container_id": 256}, "apple_calendar": {"container_id": 256},
    "mcp": {"port": None, "server": 128, "version": 128, "kind": 128, "scope_id": 128},
}


class SourceError(ValueError):
    def __init__(self, message=UNAVAILABLE, *, state="unavailable"):
        super().__init__(message)
        self.state = state


def integer(value, lower, upper):
    return type(value) is int and lower <= value <= upper


def utf8(value, lower, upper):
    if not isinstance(value, str):
        return False
    try:
        return lower <= len(value.encode("utf-8")) <= upper
    except UnicodeError:
        return False


def identifier(value, maximum):
    return (utf8(value, 1, maximum) and value.splitlines() == [value]
            and all(ord(c) >= 32 and not 127 <= ord(c) <= 159 for c in value))


def validate_config(kind, config, *, connecting=False):
    """Validate the exact storage shape before performing any I/O."""
    if not isinstance(kind, str) or kind not in CONFIG or not isinstance(config, dict):
        raise SourceError()
    fields = CONFIG[kind]
    pinned = kind == "folder" and set(config) == fields.keys() | {"device", "inode"}
    if not pinned and (set(config) != fields.keys() or (kind == "folder" and not connecting)):
        raise SourceError()
    for name, maximum in fields.items():
        value = config[name]
        if maximum is not None:
            if not identifier(value, maximum):
                raise SourceError()
            try:
                text_mask.check_identifier(name, value)
            except ValueError:
                raise SourceError() from None
    if pinned and not (integer(config["device"], 0, 2**64 - 1)
                       and integer(config["inode"], 1, 2**64 - 1)):
        raise SourceError()
    if kind == "imap":
        if not all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                   for label in config["host"].split(".")) or re.fullmatch(
                       r"(?:[0-9]+|0x[0-9a-f]+)(?:\.(?:[0-9]+|0x[0-9a-f]+))*",
                       config["host"], re.I):
            raise SourceError()
        if not all(re.fullmatch(r"[ -~]+", config[key]) for key in ("account", "mailbox")):
            raise SourceError()
    if kind == "mcp" and (not integer(config["port"], 1, 65535)
                          or config["kind"] not in ("mail", "notes", "calendar")):
        raise SourceError()
    return dict(config)


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise SourceError()
    return left


def reader_deadline(deadline):
    own = time.monotonic() + 10
    return own if deadline is None else min(own, deadline)


def instant(value):
    if isinstance(value, dt.datetime) and value.utcoffset() == dt.timedelta(0):
        return value.astimezone(UTC)
    timestamp = TIME.fullmatch(value) if isinstance(value, str) else None
    if timestamp:
        try:
            prefix, fractional = timestamp.groups()
            return dt.datetime.fromisoformat(prefix + "." + (fractional or "").ljust(6, "0") + "+00:00")
        except ValueError:
            pass
    raise SourceError()


def iso(value):
    return value.isoformat().replace("+00:00", "Z")


def matches(title, title_filter):
    return title_filter is None or STAND_UP.search(title.casefold()) is not None


def order_by_time(records):
    """Newest first, stable ties by locator in UTF-8 byte order."""
    return sorted(sorted(records, key=lambda row: row["locator"].encode("utf-8")),
                  key=lambda row: row["at"], reverse=True)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def decode(raw):
    def object_pairs(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise SourceError()
        return obj

    def invalid_constant(_):
        raise SourceError()

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs,
                          parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        raise SourceError() from None


def clip(value, size):
    return value.encode("utf-8")[:size].decode("utf-8", errors="ignore")


def pack(records, omitted, incomplete, limit, title_filter, *, clipped=False):
    """Pack eligible records. Incomplete means the latest match is unproven."""
    if incomplete and title_filter is not None:
        raise SourceError()
    ordered = order_by_time(records)
    result = {"records": [], "omitted": omitted + len(ordered),
              "limited": bool(omitted or ordered or incomplete or clipped)}
    for index, row in enumerate(ordered[:limit]):
        title, body = clip(row["title"], TITLE), clip(row["text"], TEXT)
        clipped |= title != row["title"] or body != row["text"]
        skipped = omitted + len(ordered) - index - 1
        record = {"locator": row["locator"], "title": title, "at": iso(row["at"]), "text": body}
        candidate = {"records": [*result["records"], record], "omitted": skipped,
                     "limited": bool(skipped or incomplete or clipped)}
        if len(encode(candidate)) > PAYLOAD:
            if title_filter is not None:
                raise SourceError()
            break
        result = candidate
    return result


class DeadlineSocketFile(io.RawIOBase):
    """A buffered protocol reader that checks the deadline on every recv."""
    def __init__(self, sock, deadline, budget=None):
        self.sock = sock
        self.deadline = deadline
        self.budget = budget

    def readable(self):
        return True

    def readinto(self, buf):
        self.sock.settimeout(remaining(self.deadline))
        if self.budget is not None:
            if self.budget == 0:
                raise SourceError()
            buf = memoryview(buf)[:self.budget]
        count = self.sock.recv_into(buf)
        if self.budget is not None:
            self.budget -= count
        return count


def fixed_process(argv, request, deadline, *, env=None, cwd=None):
    """Run an internal helper with bounded pipes, discarding its diagnostics."""
    data = encode(request)
    if len(data) > 4096:
        raise SourceError()
    remaining(deadline)
    try:
        with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              bufsize=0) as proc:
            try:
                out = bytearray()
                os.set_blocking(proc.stdin.fileno(), False)
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdin, selectors.EVENT_WRITE)
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    while selector.get_map():
                        for key, _ in selector.select(remaining(deadline)):
                            if key.fileobj == proc.stdin:
                                try:
                                    data = data[os.write(proc.stdin.fileno(), data):]
                                except BlockingIOError:
                                    continue
                                if not data:
                                    selector.unregister(proc.stdin)
                                    proc.stdin.close()
                            else:
                                chunk = proc.stdout.read(min(8192, WIRE + 1 - len(out)))
                                if not chunk:
                                    selector.unregister(proc.stdout)
                                out.extend(chunk)
                                if len(out) > WIRE:
                                    raise SourceError()
                if proc.wait(timeout=remaining(deadline)):
                    raise SourceError()
                return decode(out)
            finally:
                if proc.poll() is None:
                    proc.kill()
    except (OSError, subprocess.SubprocessError):
        raise SourceError() from None


def _reader(kind):
    from pmtool import source_apple, source_folder, source_imap, source_mcp
    return {"folder": source_folder, "imap": source_imap, "mcp": source_mcp,
            "apple_notes": source_apple, "apple_calendar": source_apple}[kind]


def check(kind, config, *, source_id=None, foreground=False, deadline=None):
    deadline = reader_deadline(deadline)
    config = validate_config(kind, config, connecting=True)
    checked = _reader(kind).check(kind, config, deadline, source_id=source_id,
                                  foreground=foreground)
    remaining(deadline)
    return checked


def collect(kind, config, start, end, title_filter, limit, *, source_id=None, deadline=None):
    deadline = reader_deadline(deadline)
    config = validate_config(kind, config)
    start, end = instant(start), instant(end)
    if start >= end or title_filter not in (None, "stand-up") or not integer(limit, 1, 5):
        raise SourceError()
    result = _reader(kind).collect(kind, config, start, end, title_filter, limit,
                                   deadline, source_id=source_id)
    remaining(deadline)
    return result


def targets(kind, *, deadline=None):
    from pmtool import source_apple
    return source_apple.targets(kind, reader_deadline(deadline))


def set_password(source_id, *, deadline=None):
    from pmtool import source_imap
    source_imap.set_password(source_id, deadline=deadline)


def remove_password(source_id, *, deadline=None):
    from pmtool import source_imap
    return source_imap.remove_password(source_id, reader_deadline(deadline))
