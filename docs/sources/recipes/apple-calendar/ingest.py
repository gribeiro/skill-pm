"""Recipe ingest: the events of one Apple Calendar calendar, read through one fixed script.

protocol.md beside this file says what it reads and how; this is its
implementation. pm runs it as `ingest.py fetch` or `ingest.py map` with a
JSON request on stdin and reads one JSON object from stdout. Only fetch runs
the system script tool, and only through run_script.
"""
import datetime as dt
import json
import re
import subprocess
import sys
import unicodedata

# The one place this source reads, filled in with the user. OSASCRIPT is the
# one program it runs; source.json's "reaches" names it and the Calendar app.
OSASCRIPT = "/usr/bin/osascript"
CALENDAR = "Work"

MAX_EVENTS = 1000
MAX_REPLY = 16 * 1024 * 1024
UTC = dt.timezone.utc
FAILURES = ("no_permission", "calendar_missing", "too_many_events", "calendar_failed")
FIELDS = ("uid", "summary", "start", "end", "location", "description")
TIME = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})"
                  r"(?:\.([0-9]{1,6}))?(Z|[+-][0-9]{2}:[0-9]{2})")

# JavaScript for Automation. It only reads: whose() and property getters.
# Its arguments arrive as argv; it prints one JSON object.
SCRIPT = r"""
function run(argv) {
  var start = new Date(argv[1]), end = new Date(argv[2]), limit = parseInt(argv[3], 10);
  try {
    var app = Application("Calendar");
    var calendars = app.calendars.whose({name: argv[0]})();
    if (calendars.length !== 1) return JSON.stringify({error: "calendar_missing"});
    var events = calendars[0].events.whose({_and: [
      {endDate: {_greaterThanEquals: start}}, {endDate: {_lessThan: end}}]})();
    if (events.length > limit) return JSON.stringify({error: "too_many_events"});
    var out = [];
    for (var i = 0; i < events.length; i++) {
      var event = events[i];
      if (event.alldayEvent() || event.recurrence()) continue;
      out.push({uid: event.uid(), summary: event.summary() || "",
                start: event.startDate().toISOString(), end: event.endDate().toISOString(),
                location: event.location() || "",
                description: (event.description() || "").slice(0, 8000)});
    }
    return JSON.stringify({events: out});
  } catch (error) {
    return JSON.stringify({error: error.errorNumber === -1743 ? "no_permission" : "calendar_failed"});
  }
}
"""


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
    return value.encode("utf-8", "ignore")[:size].decode("utf-8", "ignore")


def no_controls(value):
    return "".join(char for char in value if char in "\n\t"
                   or not (ord(char) < 32 or 127 <= ord(char) <= 159))


def one_line(value, size=240):
    words = " ".join(no_controls(unicodedata.normalize("NFC", value)).split())
    return clip(words, size).rstrip() or "(no title)"


def plain_text(value, size=4096):
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = no_controls(unicodedata.normalize("NFC", value))
    lines = [line.rstrip(" \t") for line in value.split("\n")]
    return clip("\n".join(lines).strip("\n"), size)


def run_script(arguments):
    """The one call to the system script tool; tests replace OSASCRIPT with a fake."""
    try:
        done = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", SCRIPT] + arguments,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=25, check=False)
    except (OSError, subprocess.SubprocessError):
        raise Failure("calendar_failed") from None
    if done.returncode != 0 or len(done.stdout) > MAX_REPLY:
        raise Failure("calendar_failed")
    try:
        return json.loads(done.stdout.decode("utf-8"))
    except ValueError:
        raise Failure("calendar_failed") from None


def fetch(request):
    since, until = instant(request["since"]), instant(request["until"])
    reply = run_script([CALENDAR, request["since"], request["until"], str(MAX_EVENTS)])
    if isinstance(reply, dict) and list(reply) == ["error"] and reply["error"] in FAILURES:
        raise Failure(reply["error"])
    if not isinstance(reply, dict) or list(reply) != ["events"] or not isinstance(
            reply["events"], list):
        raise Failure("calendar_failed")
    items = []
    for event in reply["events"]:
        if (not isinstance(event, dict) or sorted(event) != sorted(FIELDS)
                or not all(isinstance(event[field], str) for field in FIELDS)
                or not TIME.fullmatch(event["start"]) or not TIME.fullmatch(event["end"])
                or not event["uid"] or len(event["uid"].encode("utf-8")) > 200):
            raise Failure("calendar_failed")
        if since <= instant(event["end"]) < until:
            items.append({field: clip(event[field], 8000 if field == "description" else 1024)
                          for field in FIELDS})
    keys = [(item["uid"], item["start"]) for item in items]
    if len(set(keys)) != len(keys):
        raise Failure("calendar_failed")
    items.sort(key=lambda item: (item["end"], item["uid"]))
    return items[-request["max_items"]:] if items else items


def map_items(request):
    since, until = instant(request["since"]), instant(request["until"])
    records = []
    for item in request["items"]:
        at = instant(item["end"])
        if not since <= at < until:
            continue
        text = "Starts %s, ends %s." % (stamp(instant(item["start"])), stamp(at))
        description = plain_text(item["description"])
        if description:
            text += "\n\n" + description
        records.append({"from": item["uid"] + " " + item["start"],
                        "title": one_line(item["summary"]),
                        "at": stamp(at), "text": clip(text, 4096)})
    records.sort(key=lambda record: record["from"].encode("utf-8"))
    records.sort(key=lambda record: record["at"], reverse=True)
    return records[:request["max_records"]]


def reply_with(value, status=0):
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode("utf-8"))
    sys.stdout.buffer.flush()
    sys.exit(status)


def main():
    request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    try:
        if sys.argv[1] == "fetch":
            reply_with({"items": fetch(request)})
        elif sys.argv[1] == "map":
            reply_with({"records": map_items(request)})
    except Failure as failure:
        reply_with({"error": str(failure)}, 3)
    sys.exit(2)


if __name__ == "__main__":
    main()
