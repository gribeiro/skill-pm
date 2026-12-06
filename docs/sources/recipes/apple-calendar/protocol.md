# Protocol: apple-calendar

## Input

The events of the calendar named `Work` in the Calendar app on this Mac (a
made-up name; the writer puts the user's own). Only that one calendar. All-day
and repeating events are left out in this version.

## How it is reached

The ingest runs the system script tool, `/usr/bin/osascript -l JavaScript`,
once, with one fixed script that only reads: it finds the one calendar by
name, asks for the events that end in the window, and returns for each its
uid, summary, start and end dates, location and description. The first run
asks the user to allow automation of Calendar.

## One item

One event. `uid` is the event's own identifier, `summary` its title, `start`
and `end` its times in UTC as Calendar gives them (with milliseconds),
`location` and `description` as written (empty when there is none), the
description clipped to 8,000 characters.

```json
{"fields":{"uid":"string","summary":"string","start":"string","end":"string",
           "location":"string","description":"string"},
 "order":["end","uid"],
 "sample":[
  {"uid":"5B1E-0001@example.com","summary":"Stand-up","start":"2026-12-01T09:00:00.000Z",
   "end":"2026-12-01T09:15:00.000Z","location":"Room 4","description":""},
  {"uid":"5B1E-0002@example.com","summary":"Planning  review","start":"2026-12-02T13:30:00.000Z",
   "end":"2026-12-02T14:30:00.000Z","location":"","description":"Agenda:\r\n- budget\r\n- dates  \r\n"}]}
```

## Records

`from` is the uid, a space and the start time as given (one event, even if a
calendar reuses a uid). `title` is the summary on one line, runs of spaces made
one, in NFC. `at` is the end time in UTC to the second. `text` is
`Starts START, ends END.` with both times to the second, then a blank line
and the description, if any, with CRLF as LF, in NFC, trailing spaces cut from
each line, blank lines at the start and end removed, control characters other
than LF and TAB removed, clipped to 4096 bytes. The location is left out: a
place adds nothing to what was decided and can be personal.

```json
{"map":{"from":["uid","start"],"title":["summary"],"at":["end"],"text":["start","end","description"]},
 "left_out":["location"],
 "sample":[
  {"from":"5B1E-0002@example.com 2026-12-02T13:30:00.000Z","title":"Planning review",
   "at":"2026-12-02T14:30:00Z",
   "text":"Starts 2026-12-02T13:30:00Z, ends 2026-12-02T14:30:00Z.\n\nAgenda:\n- budget\n- dates"},
  {"from":"5B1E-0001@example.com 2026-12-01T09:00:00.000Z","title":"Stand-up",
   "at":"2026-12-01T09:15:00Z",
   "text":"Starts 2026-12-01T09:00:00Z, ends 2026-12-01T09:15:00Z."}]}
```

## Selection

Events whose end is in [since, until), not all-day and not repeating. Fetch
keeps the newest `max_items` by end and prints them oldest first, by end then
uid; map prints records newest first, then by `from`, at most `max_records`.

## Never

Never creates, edits, moves or deletes an event or calendar, never answers an
invitation, never reads another calendar or the attendees. Runs no other
program and uses no network. Writes no file.

## Secrets

```json
[]
```

## Failures

```json
{"no_permission":"Calendar automation is not allowed for this program yet; allow it in System Settings, Privacy and Security, Automation.",
 "calendar_missing":"There is no single calendar named Work.",
 "too_many_events":"More than 1000 events in the calendar end in the window.",
 "calendar_failed":"Calendar did not answer as expected."}
```
