"""Recipe ingest: one record per dated level-two heading in one notes file.

protocol.md beside this file says what it reads and how; this is its
implementation. pm runs it as `ingest.py fetch` or `ingest.py map` with a
JSON request on stdin and reads one JSON object from stdout.
"""
import datetime as dt
import json
import re
import sys
import unicodedata

# The one place this source reads, filled in with the user. It is the
# protocol's Input and the only path in source.json's "reaches".
NOTES_FILE = "/Users/ana/Documents/Team notes.md"
MAX_FILE = 4 * 1024 * 1024
MAX_BODY = 8 * 1024
UTC = dt.timezone.utc
HEADING = re.compile(r"## +(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})(?:[ \t].*)?")
FENCE = re.compile(r" {0,3}(```|~~~)")
TIME = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})"
                  r"(?:\.([0-9]{1,6}))?(Z|[+-][0-9]{2}:[0-9]{2})")


class Failure(Exception):
    """One of the protocol's declared failures."""


def instant(value):
    """An ISO 8601 time with Z or an offset, as an aware UTC datetime."""
    match = TIME.fullmatch(value)
    if match is None:
        raise ValueError("not a time")
    year, month, day, hour, minute, second, fraction, zone = match.groups()
    offset = dt.timedelta(0)
    if zone != "Z":
        offset = dt.timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6]))
        offset = -offset if zone[0] == "-" else offset
    moment = dt.datetime(int(year), int(month), int(day), int(hour), int(minute),
                         int(second), int((fraction or "0").ljust(6, "0")),
                         tzinfo=dt.timezone(offset))
    return moment.astimezone(UTC)


def stamp(moment):
    """UTC as 2026-12-02T14:00:00Z, without strftime or the locale."""
    moment = moment.astimezone(UTC)
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % (
        moment.year, moment.month, moment.day, moment.hour, moment.minute, moment.second)


def midnight(date):
    """The date's midnight UTC, or None when it is not a real date."""
    try:
        return dt.datetime(int(date[0:4]), int(date[5:7]), int(date[8:10]), tzinfo=UTC)
    except ValueError:
        return None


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


def read_notes():
    try:
        with open(NOTES_FILE, "rb") as notes:
            raw = notes.read(MAX_FILE + 1)
    except OSError:
        raise Failure("file_missing") from None
    if len(raw) > MAX_FILE:
        raise Failure("file_too_big")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Failure("not_utf8") from None
    return text[1:] if text.startswith("\ufeff") else text


def entries(text):
    """Yield (line number, date, heading, body) for each dated entry."""
    lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
    current = None
    fence = None
    for number, line in enumerate(lines, 1):
        bare = line.rstrip("\r\n")
        marker = FENCE.match(bare)
        if fence is not None:
            if marker and marker.group(1) == fence:
                fence = None
        elif marker:
            fence = marker.group(1)
        elif bare.startswith("## "):
            if current is not None:
                yield current
            match = HEADING.fullmatch(bare)
            current = None
            if match and midnight(match.group("date")) is not None:
                current = (number, match.group("date"), bare[3:].strip(), [])
            continue
        if current is not None:
            current[3].append(line)
    if current is not None:
        yield current


def fetch(request):
    since, until = instant(request["since"]), instant(request["until"])
    counts = {}
    items = []
    for number, date, heading, body in entries(read_notes()):
        counts[date] = counts.get(date, 0) + 1
        if since <= midnight(date) < until:
            items.append({"date": date, "n": counts[date], "line": number,
                          "heading": clip(heading, 1024),
                          "body": clip("".join(body), MAX_BODY)})
    items.sort(key=lambda item: (item["date"], item["n"]))
    return items[-request["max_items"]:] if items else items


def map_items(request):
    since, until = instant(request["since"]), instant(request["until"])
    records = []
    for item in request["items"]:
        at = midnight(item["date"])
        if at is None or not since <= at < until:
            continue
        records.append({"from": "%s#%d" % (item["date"], item["n"]),
                        "title": one_line(item["heading"]),
                        "at": stamp(at),
                        "text": plain_text(item["body"])})
    # Newest first, then from in UTF-8 byte order: never dict or input order.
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
