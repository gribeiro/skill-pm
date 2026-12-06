"""Recipe ingest: the rows of one CSV or JSON export file another tool writes.

protocol.md beside this file says what it reads and how; this is its
implementation. pm runs it as `ingest.py fetch` or `ingest.py map` with a
JSON request on stdin and reads one JSON object from stdout.
"""
import csv
import datetime as dt
import io
import json
import re
import sys
import unicodedata

# The one place this source reads, filled in with the user. It is the
# protocol's Input and the only path in source.json's "reaches".
EXPORT_FILE = "/Users/ana/Exports/tracker.csv"
# Item field -> the export's column (CSV header or JSON key).
COLUMNS = {"id": "ID", "when": "Date", "title": "Title", "notes": "Notes", "owner": "Owner"}
# The offset of times written without one, as the user named it. Never the
# computer's own zone: pm runs the ingest with TZ=UTC, and the user may travel.
EXPORT_OFFSET = dt.timezone(dt.timedelta(hours=1))

MAX_FILE = 4 * 1024 * 1024
UTC = dt.timezone.utc
WHEN = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})"
                  r"(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6}))?)?"
                  r"(Z|[+-][0-9]{2}:[0-9]{2})?)?")


class Failure(Exception):
    """One of the protocol's declared failures."""


def moment(value):
    """`when` in UTC, or None when it is not a date or date and time."""
    match = WHEN.fullmatch(value.strip())
    if match is None:
        return None
    year, month, day, hour, minute, second, fraction, zone = match.groups()
    if zone is None:
        offset = EXPORT_OFFSET
    elif zone == "Z":
        offset = UTC
    else:
        delta = dt.timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6]))
        offset = dt.timezone(-delta if zone[0] == "-" else delta)
    try:
        local = dt.datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0),
                            int(second or 0), int((fraction or "0").ljust(6, "0")),
                            tzinfo=offset)
    except ValueError:
        return None
    return local.astimezone(UTC)


def instant(value):
    """pm's since and until: ISO 8601 in UTC with Z."""
    found = moment(value)
    if found is None or not value.endswith("Z"):
        raise ValueError("not a UTC time")
    return found


def stamp(value):
    """UTC as 2026-12-02T14:00:00Z, without strftime or the locale."""
    value = value.astimezone(UTC)
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % (
        value.year, value.month, value.day, value.hour, value.minute, value.second)


def clip(value, size):
    """At most `size` bytes of UTF-8, never cutting a character in half."""
    return value.encode("utf-8")[:size].decode("utf-8", "ignore")


def no_controls(value):
    return "".join(char for char in value if char in "\n\t"
                   or not (ord(char) < 32 or 127 <= ord(char) <= 159))


def one_line(value, size=240):
    words = " ".join(no_controls(unicodedata.normalize("NFC", value)).split())
    return clip(words, size).rstrip() or "(untitled)"


def plain_text(value, size=4096):
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = no_controls(unicodedata.normalize("NFC", value))
    lines = [line.rstrip(" \t") for line in value.split("\n")]
    return clip("\n".join(lines).strip("\n"), size)


def read_export():
    try:
        with open(EXPORT_FILE, "rb") as export:
            raw = export.read(MAX_FILE + 1)
    except OSError:
        raise Failure("file_missing") from None
    if len(raw) > MAX_FILE:
        raise Failure("file_too_big")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Failure("not_utf8") from None


def rows(text):
    """Each row as {item field: text}, from a CSV header or JSON keys."""
    if EXPORT_FILE.lower().endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError:
            raise Failure("bad_json_export") from None
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise Failure("bad_json_export")
        for row in data:
            if not all(isinstance(row.get(column), str) for column in COLUMNS.values()):
                raise Failure("columns_changed")
            yield {field: row[column] for field, column in COLUMNS.items()}
        return
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, [])
    if not set(COLUMNS.values()) <= set(header):
        raise Failure("columns_changed")
    where = {field: header.index(column) for field, column in COLUMNS.items()}
    for cells in reader:
        if not any(cells):
            continue
        cells = cells + [""] * (len(header) - len(cells))
        yield {field: cells[index] for field, index in where.items()}


def fetch(request):
    since, until = instant(request["since"]), instant(request["until"])
    chosen = []
    seen = set()
    for row in rows(read_export()):
        name = row["id"]
        if not name.strip() or len(name.encode("utf-8")) > 256 or "\n" in name or "\t" in name:
            continue
        if row["id"] in seen:
            raise Failure("duplicate_id")
        seen.add(row["id"])
        when = moment(row["when"])
        if when is not None and since <= when < until:
            chosen.append((when, row["id"], row))
    chosen.sort(key=lambda entry: (entry[0], entry[1]))
    kept = chosen[-request["max_items"]:] if chosen else chosen
    items = [{field: clip(row[field], 4096) for field in COLUMNS} for _, _, row in kept]
    items.sort(key=lambda item: item["id"])
    return items


def map_items(request):
    since, until = instant(request["since"]), instant(request["until"])
    records = []
    for item in request["items"]:
        at = moment(item["when"])
        if at is None or not since <= at < until:
            continue
        records.append({"from": item["id"], "title": one_line(item["title"]),
                        "at": stamp(at), "text": plain_text(item["notes"])})
    records.sort(key=lambda record: record["from"].encode("utf-8"))
    records.sort(key=lambda record: record["at"], reverse=True)
    return records[:request["max_records"]]


def reply(value, status=0):
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode("utf-8"))
    sys.stdout.buffer.flush()
    sys.exit(status)


def main():
    request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    try:
        if sys.argv[1] == "fetch":
            reply({"items": fetch(request)})
        elif sys.argv[1] == "map":
            reply({"records": map_items(request)})
    except Failure as failure:
        reply({"error": str(failure)}, 3)
    sys.exit(2)


if __name__ == "__main__":
    main()
