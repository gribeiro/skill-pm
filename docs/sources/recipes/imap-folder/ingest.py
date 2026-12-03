"""Recipe ingest: messages of one IMAP folder, opened read-only with EXAMINE.

protocol.md beside this file says what it reads and how; this is its
implementation. pm runs it as `ingest.py fetch` or `ingest.py map` with a
JSON request on stdin and reads one JSON object from stdout. Only fetch gets
the app password, and only fetch talks to the server.
"""
import datetime as dt
from email import policy
from email.parser import BytesParser
import imaplib
import json
import re
import ssl
import sys
import unicodedata

# The one place this source reads, filled in with the user. HOST:PORT is the
# only entry in source.json's "reaches". CA_FILE stays None (the system's
# trusted certificates); a test points it at its own test authority.
HOST = "imap.example.com"
PORT = 993
ACCOUNT = "ana@example.com"
FOLDER = "Standup"
CA_FILE = None

MAX_UIDS = 1000
MAX_MESSAGE = 64 * 1024
MAX_BODY = 8 * 1024
UTC = dt.timezone.utc
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
TIME = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})"
                  r"(?:\.([0-9]{1,6}))?(Z|[+-][0-9]{2}:[0-9]{2})")
INTERNALDATE = re.compile(rb' ?([0-9]{1,2})-([A-Za-z]{3})-([0-9]{4}) '
                          rb'([0-9]{2}):([0-9]{2}):([0-9]{2}) ([+-])([0-9]{2})([0-9]{2})')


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


def clip(value, size):
    """At most `size` bytes of UTF-8, never cutting a character in half."""
    return value.encode("utf-8")[:size].decode("utf-8", "ignore")


def no_controls(value):
    return "".join(char for char in value if char in "\n\t"
                   or not (ord(char) < 32 or 127 <= ord(char) <= 159))


def one_line(value, size=240):
    words = " ".join(no_controls(unicodedata.normalize("NFC", value)).split())
    return clip(words, size).rstrip() or "(no subject)"


def plain_text(value, size=4096):
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = no_controls(unicodedata.normalize("NFC", value))
    lines = [line.rstrip(" \t") for line in value.split("\n")]
    return clip("\n".join(lines).strip("\n"), size)


def search_day(moment):
    """An IMAP search date such as 1-Dec-2026, with English month names."""
    return "%d-%s-%04d" % (moment.day, MONTHS[moment.month - 1], moment.year)


def internal_date(raw):
    """INTERNALDATE in UTC, parsed here: imaplib's helper uses the local clock zone."""
    match = INTERNALDATE.fullmatch(raw)
    if match is None or match.group(2).decode("ascii").title() not in MONTHS:
        raise Failure("server_error")
    day, month, year, hour, minute, second, sign, zone_h, zone_m = match.groups()
    offset = dt.timedelta(hours=int(zone_h), minutes=int(zone_m))
    zone = dt.timezone(offset if sign == b"+" else -offset)
    moment = dt.datetime(int(year), MONTHS.index(month.decode("ascii").title()) + 1,
                         int(day), int(hour), int(minute), int(second), tzinfo=zone)
    return moment.astimezone(UTC)


def quoted(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def connect():
    context = ssl.create_default_context(cafile=CA_FILE)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise Failure("tls_failed")
    try:
        return imaplib.IMAP4_SSL(HOST, PORT, ssl_context=context, timeout=20)
    except ssl.SSLError:
        raise Failure("tls_failed") from None
    except OSError:
        raise Failure("server_unreachable") from None


def open_read_only(imap, password):
    try:
        imap.login(ACCOUNT, password)
    except imaplib.IMAP4.error:
        raise Failure("login_refused") from None
    # readonly=True sends EXAMINE, never SELECT. The server must confirm it.
    status, _ = imap.select(quoted(FOLDER), readonly=True)
    if status != "OK":
        raise Failure("folder_missing")
    if "READ-ONLY" not in imap.untagged_responses:
        raise Failure("folder_missing")
    _, validity = imap.response("UIDVALIDITY")
    if len(validity or []) != 1 or not re.fullmatch(rb"[1-9][0-9]{0,9}", validity[0] or b""):
        raise Failure("server_error")
    return int(validity[0])


def search(imap, since, until):
    # Server dates are whole days in its own zone: pad a day either side, then
    # compare INTERNALDATE exactly here.
    status, data = imap.uid("SEARCH", "SINCE", search_day(since - dt.timedelta(days=1)),
                            "BEFORE", search_day(until + dt.timedelta(days=1)))
    if status != "OK" or len(data) != 1 or not isinstance(data[0], bytes):
        raise Failure("server_error")
    uids = data[0].split()
    if len(uids) > MAX_UIDS:
        raise Failure("too_many_messages")
    if any(not re.fullmatch(rb"[1-9][0-9]{0,9}", uid) for uid in uids):
        raise Failure("server_error")
    return sorted({int(uid) for uid in uids})


def metadata(imap, uids):
    """{uid: (INTERNALDATE in UTC, size)} for the given UIDs."""
    found = {}
    if not uids:
        return found
    status, data = imap.uid("FETCH", ",".join(str(uid) for uid in uids),
                            "(UID INTERNALDATE RFC822.SIZE)")
    if status != "OK":
        raise Failure("server_error")
    for line in data:
        if not isinstance(line, bytes):
            raise Failure("server_error")
        uid = re.search(rb"\bUID ([0-9]+)", line)
        date = re.search(rb'\bINTERNALDATE "([^"]+)"', line)
        size = re.search(rb"\bRFC822\.SIZE ([0-9]+)", line)
        if not (uid and date and size):
            raise Failure("server_error")
        found[int(uid.group(1))] = (internal_date(date.group(1)), int(size.group(1)))
    return found


def message(imap, uid):
    """The raw message, read with BODY.PEEK so its unread mark stays."""
    status, data = imap.uid("FETCH", str(uid), "(BODY.PEEK[])")
    if status != "OK":
        raise Failure("server_error")
    parts = [part for part in data if isinstance(part, tuple)]
    if len(parts) != 1 or len(parts[0]) != 2:
        raise Failure("server_error")
    prefix, raw = parts[0]
    trailer = b" ".join(part for part in data if isinstance(part, bytes))
    if not re.search(rb"\bUID %d\b" % uid, prefix + b" " + trailer):
        raise Failure("server_error")
    if len(raw) > MAX_MESSAGE:
        raise Failure("server_error")
    return raw


def first_plain_text(raw):
    parsed = BytesParser(policy=policy.default).parsebytes(raw)
    part = parsed.get_body(preferencelist=("plain",))
    if part is None or part.is_attachment():
        return None
    try:
        body = part.get_content()
    except (LookupError, UnicodeError, ValueError):
        return None
    return {"subject": str(parsed.get("Subject", "")), "sender": str(parsed.get("From", "")),
            "body": body}


def fetch(request):
    since, until = instant(request["since"]), instant(request["until"])
    password = request["secrets"]["password"]
    imap = connect()
    try:
        validity = open_read_only(imap, password)
        found = metadata(imap, search(imap, since, until))
        chosen = sorted((date, uid) for uid, (date, size) in found.items()
                        if since <= date < until and size <= MAX_MESSAGE)
        items = []
        for date, uid in chosen[-request["max_items"]:] if chosen else chosen:
            parts = first_plain_text(message(imap, uid))
            if parts is None:
                continue
            items.append({"validity": validity, "uid": uid, "date": stamp(date),
                          "subject": clip(parts["subject"], 1024),
                          "sender": clip(parts["sender"], 1024),
                          "body": clip(parts["body"], MAX_BODY)})
        return items
    except imaplib.IMAP4.error:
        raise Failure("server_error") from None
    except OSError:
        raise Failure("server_unreachable") from None
    finally:
        try:
            imap.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def map_items(request):
    since, until = instant(request["since"]), instant(request["until"])
    records = []
    for item in request["items"]:
        at = instant(item["date"])
        if not since <= at < until:
            continue
        records.append({"from": "%d/%d" % (item["validity"], item["uid"]),
                        "title": one_line(item["subject"]),
                        "at": stamp(at),
                        "text": plain_text(item["body"])})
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
