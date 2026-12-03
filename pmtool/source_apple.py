"""Fixed Apple Automation getters. Scope and date parameters travel on stdin."""
import datetime as dt
from html.parser import HTMLParser
import os
from pathlib import Path
import sys
import tempfile

from pmtool.source_readers import (
    AUTOMATION, METADATA, SourceError, WIRE, fixed_process, identifier,
    instant, integer, iso, matches, order_by_time, pack, utf8,
)

OSASCRIPT = "/usr/bin/osascript"
SCRIPT = Path(__file__).resolve().parent / "templates" / "sources" / "apple.js"
KINDS = ("apple_notes", "apple_calendar")


class _NoteText(HTMLParser):
    BLOCK = {"div", "p", "li", "tr", "section", "h1", "h2", "h3", "br"}
    SUPPRESSED = {"script", "style", "template", "object", "iframe", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SUPPRESSED:
            self.hidden.append(tag)
        elif not self.hidden and tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _plain_html(html):
    parser = _NoteText()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts).strip()


def _get(kind, operation, deadline, *, foreground=False, **params):
    if sys.platform != "darwin" or kind not in KINDS:
        raise SourceError()
    request = dict(params, kind=kind, operation=operation,
                   foreground=foreground is True, uid=os.geteuid())
    with tempfile.TemporaryDirectory(prefix="skillpm-source-") as cwd:
        reply = fixed_process([OSASCRIPT, "-l", "JavaScript", str(SCRIPT)],
                              request, deadline, cwd=cwd)
    if reply == {"status": "denied"}:
        raise SourceError(AUTOMATION, state="needs_access")
    if not isinstance(reply, dict) or reply.get("status") != "ok":
        raise SourceError()
    return reply


def targets(kind, deadline):
    reply = _get(kind, "targets", deadline, foreground=True)
    if set(reply) != {"status", "targets"}:
        raise SourceError()
    rows = reply["targets"]
    if not isinstance(rows, list) or len(rows) > METADATA:
        raise SourceError()
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"id", "name"}
                or not identifier(row["id"], 256) or row["id"] in seen
                or not utf8(row["name"], 0, WIRE)):
            raise SourceError()
        seen.add(row["id"])
    return {"targets": rows}


def _scoped(kind, config, operation, deadline, expected, **params):
    scope = config["container_id"]
    reply = _get(kind, operation, deadline, scope_id=scope, **params)
    if set(reply) != {"status", "scope_id", *expected} or reply["scope_id"] != scope:
        raise SourceError()
    return reply


def check(kind, config, deadline, *, foreground=False, **_):
    _scoped(kind, config, "check", deadline, (), foreground=foreground)
    return config


def _millisecond_bound(value):
    # JXA dates have millisecond precision. Round both half-open bounds up.
    return value + dt.timedelta(microseconds=(-value.microsecond) % 1000)


def collect(kind, config, start, end, title_filter, limit, deadline, **_):
    try:
        a, b = _millisecond_bound(start), _millisecond_bound(end)
    except OverflowError:
        raise SourceError() from None
    if a == b:
        check(kind, config, deadline)
        return pack([], 0, False, limit, title_filter)
    bounds = {"start": iso(a), "end": iso(b)}
    listing = _scoped(kind, config, "metadata", deadline,
                      ("records", "omitted", "complete"), **bounds)
    rows, omitted, complete = listing["records"], listing["omitted"], listing["complete"]
    if (not isinstance(rows, list) or len(rows) > METADATA
            or not integer(omitted, 0, METADATA) or type(complete) is not bool
            or (not complete and title_filter is not None)):
        raise SourceError()
    seen, eligible = set(), []
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"locator", "title", "at"}
                or not identifier(row["locator"], 256) or row["locator"] in seen
                or not utf8(row["title"], 0, WIRE)):
            raise SourceError()
        seen.add(row["locator"])
        at = instant(row["at"])
        if not start <= at < end:
            raise SourceError()
        if matches(row["title"], title_filter):
            eligible.append(dict(row, at=at))

    records, clipped = [], False
    for index, row in enumerate(order_by_time(eligible)):
        if len(records) == limit:
            omitted += len(eligible) - index
            break
        body = _scoped(kind, config, "body", deadline, ("locator", "at", "text", "clipped"),
                       locator=row["locator"], at=iso(row["at"]), **bounds)
        if (body["locator"] != row["locator"] or instant(body["at"]) != row["at"]
                or type(body["clipped"]) is not bool):
            raise SourceError()
        if body["text"] is None and kind == "apple_notes" and not body["clipped"]:
            omitted += 1
            continue
        if not utf8(body["text"], 0, WIRE):
            raise SourceError()
        clipped |= body["clipped"]
        text = _plain_html(body["text"]) if kind == "apple_notes" else body["text"]
        records.append(dict(row, text=text))
    return pack(records, omitted, not complete, limit, title_filter, clipped=clipped)
