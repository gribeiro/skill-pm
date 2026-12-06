"""Recipe ingest: the notes of one Apple Notes folder, read through one fixed script.

protocol.md beside this file says what it reads and how; this is its
implementation. pm runs it as `ingest.py fetch` or `ingest.py map` with a
JSON request on stdin and reads one JSON object from stdout. Only fetch runs
the system script tool, and only through run_script.
"""
import datetime as dt
from html.parser import HTMLParser
import json
import re
import subprocess
import sys
import unicodedata

# The one place this source reads, filled in with the user. OSASCRIPT is the
# one program it runs; source.json's "reaches" names it and the Notes app.
OSASCRIPT = "/usr/bin/osascript"
ACCOUNT = "iCloud"
FOLDER = "Stand-up"

MAX_NOTES = 1000
MAX_REPLY = 16 * 1024 * 1024
UTC = dt.timezone.utc
FAILURES = ("no_permission", "folder_missing", "too_many_notes", "notes_failed")
FIELDS = ("id", "name", "created", "modified", "body")
TIME = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})"
                  r"(?:\.([0-9]{1,6}))?(Z|[+-][0-9]{2}:[0-9]{2})")

# JavaScript for Automation. It only reads: whose() and property getters.
# Its arguments arrive as argv; it prints one JSON object.
SCRIPT = r"""
function run(argv) {
  var start = new Date(argv[2]), end = new Date(argv[3]), limit = parseInt(argv[4], 10);
  try {
    var app = Application("Notes");
    var accounts = app.accounts.whose({name: argv[0]})();
    if (accounts.length !== 1) return JSON.stringify({error: "folder_missing"});
    var folders = accounts[0].folders.whose({name: argv[1]})();
    if (folders.length !== 1) return JSON.stringify({error: "folder_missing"});
    var notes = folders[0].notes.whose({_and: [
      {creationDate: {_greaterThanEquals: start}}, {creationDate: {_lessThan: end}}]})();
    if (notes.length > limit) return JSON.stringify({error: "too_many_notes"});
    var out = [];
    for (var i = 0; i < notes.length; i++) {
      var note = notes[i];
      if (note.passwordProtected()) continue;
      out.push({id: note.id(), name: note.name(),
                created: note.creationDate().toISOString(),
                modified: note.modificationDate().toISOString(),
                body: note.body().slice(0, 12000)});
    }
    return JSON.stringify({notes: out});
  } catch (error) {
    return JSON.stringify({error: error.errorNumber === -1743 ? "no_permission" : "notes_failed"});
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
    return clip(words, size).rstrip() or "(untitled)"


def plain_text(value, size=4096):
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    value = no_controls(unicodedata.normalize("NFC", value))
    lines = [line.rstrip(" \t") for line in value.split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return clip(text.strip("\n"), size)


class _NoteText(HTMLParser):
    """Notes' HTML body to text: blocks start lines, <br> adds one."""
    BLOCK = {"div", "p", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
             "tr", "table", "blockquote", "pre", "section"}
    HIDDEN = {"script", "style", "template", "head", "title", "object", "iframe", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def _line(self):
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
        elif self.hidden:
            return
        elif tag == "br":
            self.parts.append("\n")
        elif tag in self.BLOCK:
            self._line()

    def handle_endtag(self, tag):
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in self.BLOCK:
            self._line()

    def handle_startendtag(self, tag, attrs):
        if tag == "br" and not self.hidden:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_text(html):
    parser = _NoteText()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)


def run_script(arguments):
    """The one call to the system script tool; tests replace OSASCRIPT with a fake."""
    try:
        done = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", SCRIPT] + arguments,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=25, check=False)
    except (OSError, subprocess.SubprocessError):
        raise Failure("notes_failed") from None
    if done.returncode != 0 or len(done.stdout) > MAX_REPLY:
        raise Failure("notes_failed")
    try:
        return json.loads(done.stdout.decode("utf-8"))
    except ValueError:
        raise Failure("notes_failed") from None


def fetch(request):
    since, until = instant(request["since"]), instant(request["until"])
    reply = run_script([ACCOUNT, FOLDER, request["since"], request["until"], str(MAX_NOTES)])
    if isinstance(reply, dict) and list(reply) == ["error"] and reply["error"] in FAILURES:
        raise Failure(reply["error"])
    if not isinstance(reply, dict) or list(reply) != ["notes"] or not isinstance(
            reply["notes"], list):
        raise Failure("notes_failed")
    items = []
    for note in reply["notes"]:
        if (not isinstance(note, dict) or sorted(note) != sorted(FIELDS)
                or not all(isinstance(note[field], str) for field in FIELDS)
                or not TIME.fullmatch(note["created"]) or not TIME.fullmatch(note["modified"])):
            raise Failure("notes_failed")
        if since <= instant(note["created"]) < until:
            items.append({field: clip(note[field], 12000 if field == "body" else 1024)
                          for field in FIELDS})
    ids = [item["id"] for item in items]
    if len(set(ids)) != len(ids) or any(len(id_.encode("utf-8")) > 256 for id_ in ids):
        raise Failure("notes_failed")
    items.sort(key=lambda item: (item["created"], item["id"]))
    return items[-request["max_items"]:] if items else items


def map_items(request):
    since, until = instant(request["since"]), instant(request["until"])
    records = []
    for item in request["items"]:
        at = instant(item["created"])
        if not since <= at < until:
            continue
        records.append({"from": item["id"], "title": one_line(item["name"]),
                        "at": stamp(at), "text": plain_text(html_text(item["body"]))})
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
