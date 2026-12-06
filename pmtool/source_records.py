"""Strict JSON, item and record validation, and bounded job selection."""
import datetime as dt
import json
import re

MAX_ITEMS = 200
MAX_RECORDS = 50
ITEM_BYTES = 16 * 1024
STDOUT_BYTES = 256 * 1024
STDERR_BYTES = 8 * 1024
PAYLOAD = 32 * 1024
TEXT = 4096
TITLE = 240
UTC = dt.timezone.utc
RECORD_FIELDS = ("from", "title", "at", "text")
FIXED_REASONS = frozenset((
    "exit_status", "timed_out", "output_too_big", "not_json", "bad_shape", "bad_item",
    "items_out_of_order", "bad_record", "undeclared_error", "printed_secret",
    "not_deterministic", "not_conforming", "uses_left_out_field", "bad_protocol",
    "input_changed",
))
TIME = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
                  r"(?:\.([0-9]{1,6}))?Z")


class SourceError(ValueError):
    """A fixed public reason, with optional details for trusted callers."""

    def __init__(self, reason, *, index=None, field=None, locator=None, meaning=None):
        self.reason = reason
        self.index = index
        self.field = field
        self.locator = locator
        self.meaning = meaning
        self.diagnostic = ""
        message = reason
        if index is not None:
            message += " %s" % index
        if field is not None:
            message += " %s" % field
        super().__init__(message)


def utf8(value, lower, upper):
    if not isinstance(value, str):
        return False
    try:
        return lower <= len(value.encode("utf-8")) <= upper
    except UnicodeError:
        return False


def controls(value, allowed=""):
    return any((ord(char) < 32 or 127 <= ord(char) <= 159) and char not in allowed
               for char in value)


def identifier(value, maximum):
    return (utf8(value, 1, maximum) and not controls(value)
            and "\u2028" not in value and "\u2029" not in value)


def instant(value):
    if isinstance(value, dt.datetime) and value.utcoffset() == dt.timedelta(0):
        return value.astimezone(UTC)
    stamp = TIME.fullmatch(value) if isinstance(value, str) else None
    if stamp:
        try:
            prefix, fraction = stamp.groups()
            return dt.datetime.fromisoformat(prefix + "." + (fraction or "").ljust(6, "0")
                                             + "+00:00")
        except ValueError:
            pass
    raise SourceError("bad_shape")


def iso(value):
    return instant(value).isoformat().replace("+00:00", "Z")


def shape(value, keys):
    if not isinstance(value, dict) or value.keys() != set(keys):
        raise SourceError("bad_shape")
    return value


def encode(value):
    """Canonical JSON, used for sample comparison and process stdin."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def decode(raw):
    def object_pairs(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError()
        return obj

    def invalid_constant(_):
        raise ValueError()

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=object_pairs,
                          parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        raise SourceError("not_json") from None


def clip(value, size):
    return value.encode("utf-8")[:size].decode("utf-8", errors="ignore")


def validate_items(items, protocol, *, limit=MAX_ITEMS):
    if not isinstance(items, list) or len(items) > limit:
        raise SourceError("bad_shape")
    fields, order = protocol.fields, protocol.order
    previous = None
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict) or item.keys() != fields.keys():
            raise SourceError("bad_item", index=index, field="fields")
        for name, kind in fields.items():
            valid = (type(item[name]) is int if kind == "integer"
                     else utf8(item[name], 0, ITEM_BYTES))
            if not valid:
                raise SourceError("bad_item", index=index, field=name)
        try:
            sized = len(encode(item)) <= ITEM_BYTES
        except ValueError:
            sized = False
        if not sized:
            raise SourceError("bad_item", index=index, field="size")
        key = tuple(item[name] for name in order)
        if previous is not None and key < previous:
            raise SourceError("items_out_of_order")
        previous = key
    return items


def validate_records(records, *, limit=MAX_RECORDS):
    if not isinstance(records, list) or len(records) > limit:
        raise SourceError("bad_shape")
    seen = set()
    for index, record in enumerate(records, 1):
        def bad(field):
            return SourceError("bad_record", index=index, field=field)

        if not isinstance(record, dict) or record.keys() != set(RECORD_FIELDS):
            raise bad("fields")
        if not identifier(record["from"], 256) or record["from"] in seen:
            raise bad("from")
        seen.add(record["from"])
        if not identifier(record["title"], TITLE):
            raise bad("title")
        at = record["at"]
        if not isinstance(at, str):
            raise bad("at")
        try:
            instant(at)
        except SourceError:
            raise bad("at") from None
        value = record["text"]
        if not utf8(value, 0, TEXT) or controls(value, "\n\t"):
            raise bad("text")
    return records


def order_by_time(records):
    """Newest first, then stable id in UTF-8 byte order."""
    return sorted(sorted(records, key=lambda row: row["from"].encode("utf-8")),
                  key=lambda row: instant(row["at"]), reverse=True)


def window(since, until):
    since, until = instant(since), instant(until)
    if since >= until:
        raise SourceError("bad_shape")
    return since, until


def pack(records, since, until, *, limit=5, budget=PAYLOAD, omitted=0, clipped=0):
    """Select records and fit the JSON envelope in the caller's byte budget."""
    since, until = window(since, until)
    if type(limit) is not int or not 1 <= limit <= MAX_RECORDS:
        raise SourceError("bad_shape")
    ordered = order_by_time(row for row in records if since <= instant(row["at"]) < until)
    result = {"records": [], "omitted": omitted + len(ordered),
              "limited": bool(omitted or ordered or clipped)}
    for index, row in enumerate(ordered[:limit]):
        skipped = omitted + len(ordered) - index - 1
        candidate = {"records": [*result["records"], row], "omitted": skipped,
                     "limited": bool(skipped or clipped)}
        if len(encode(candidate)) > budget:
            break
        result = candidate
    return result
