# Protocol: notes-file-headings

## Input

One Markdown file of running notes: `/Users/ana/Documents/Team notes.md`
(a made-up path; the writer puts the user's own). Each entry starts with a
level-two heading that begins with a date, such as `## 2026-12-02 Stand-up`,
and runs to the next level-two heading.

## How it is reached

The ingest opens that one file read-only and reads at most 4 MiB of it. It
does not list the folder, open any other file or use the network.

## One item

One dated entry. `date` is the heading's date, `n` its number among the
entries with that date (1 for the first, counted from the top of the file),
`line` the heading's line number, `heading` the heading text after `## `, and
`body` the lines after the heading up to the next `## ` line, as written.
A `## ` line inside a fenced code block is not a heading. A level-two heading
that does not begin with a valid date ends the previous entry and is skipped,
as is everything before the first dated heading.

```json
{"fields":{"date":"string","n":"integer","line":"integer","heading":"string","body":"string"},
 "order":["date","n"],
 "sample":[
  {"date":"2026-12-01","n":1,"line":3,"heading":"2026-12-01 Planning",
   "body":"Agreed: Bo drafts the plan.  \r\nOpen: budget.\n"},
  {"date":"2026-12-02","n":1,"line":10,"heading":"2026-12-02   Stand-up",
   "body":"\nDone: export.\nNext: Ana ships Friday.\n\n"},
  {"date":"2026-12-02","n":2,"line":15,"heading":"2026-12-02 Stand-up (afternoon)",
   "body":"Cafe\u0301 menu fixed.\tTabs stay.\n"}]}
```

## Records

`from` is the date, `#` and `n` (`2026-12-02#2`): stable while entries above
it are edited, unlike the line number. `title` is the heading text on one line
with runs of spaces made one, in NFC. `at` is midnight UTC of the date. `text`
is the body with CRLF and CR as LF, in NFC, trailing spaces and tabs cut from
each line, blank lines at the start and end removed, control characters other
than LF and TAB removed, clipped to 4096 bytes of UTF-8. `line` is left out: it
changes whenever an entry above is edited, so a record must not depend on it.

```json
{"map":{"from":["date","n"],"title":["heading"],"at":["date"],"text":["body"]},
 "left_out":["line"],
 "sample":[
  {"from":"2026-12-02#1","title":"2026-12-02 Stand-up","at":"2026-12-02T00:00:00Z",
   "text":"Done: export.\nNext: Ana ships Friday."},
  {"from":"2026-12-02#2","title":"2026-12-02 Stand-up (afternoon)","at":"2026-12-02T00:00:00Z",
   "text":"Caf\u00e9 menu fixed.\tTabs stay."},
  {"from":"2026-12-01#1","title":"2026-12-01 Planning","at":"2026-12-01T00:00:00Z",
   "text":"Agreed: Bo drafts the plan.\nOpen: budget."}]}
```

## Selection

Entries whose date at midnight UTC is in [since, until). Fetch keeps the
newest `max_items` by date and number and prints them oldest first; map
prints records newest first, then by `from`, at most `max_records`.

## Never

Never writes, renames or deletes the notes file or anything else. Never opens
another file or folder. Never uses the network or runs a program.

## Secrets

```json
[]
```

## Failures

```json
{"file_missing":"The notes file does not exist or cannot be opened.",
 "file_too_big":"The notes file is larger than 4 MiB.",
 "not_utf8":"The notes file is not UTF-8 text."}
```
