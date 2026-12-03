# Protocol: export-file

## Input

One export file that another tool writes: `/Users/ana/Exports/tracker.csv`
(a made-up path; the writer puts the user's own). A `.csv` file has a header
row naming the columns `ID`, `Date`, `Title`, `Notes` and `Owner` (other
columns are ignored); a `.json` file holds a list of objects with those keys.
The tool's times have no zone of their own unless written with one: such a
time is read at UTC+01:00, the offset the user named, never this computer's
zone.

## How it is reached

The ingest opens that one file read-only and reads at most 4 MiB of it. It
does not list the folder, open any other file, run a program or use the
network.

## One item

One row. Each field is the column's text as written: `id` from `ID`, `when`
from `Date`, `title` from `Title`, `notes` from `Notes`, `owner` from `Owner`.
`when` is a date (`2026-12-02`) or a date and time (`2026-12-02T10:30`, a space
instead of `T`, seconds optional), with `Z` or an offset or none. A row is
skipped when its ID is empty, longer than 256 bytes or holds a line break or
tab, or when its `when` is neither.

```json
{"fields":{"id":"string","when":"string","title":"string","notes":"string","owner":"string"},
 "order":["id"],
 "sample":[
  {"id":"T-12","when":"2026-12-02T10:30:00+01:00","title":"Stand-up notes",
   "notes":"Done: export.\nNext: Ana ships Friday.","owner":"Ana"},
  {"id":"T-13","when":"2026-12-02","title":"Ship  the  export","notes":"","owner":"Bo"},
  {"id":"T-9","when":"2026-12-01 16:45","title":"Budget",
   "notes":"Cafe\u0301 costs\r\nstay flat.  ","owner":""}]}
```

## Records

`from` is the ID. `title` is the title on one line, runs of spaces made one,
in NFC. `at` is `when` in UTC to the second: with its own `Z` or offset as
written, else at UTC+01:00; a date alone is midnight at UTC+01:00. `text` is
the notes with CRLF and CR as LF, in NFC, trailing spaces cut from each line,
blank lines at the start and end removed, control characters other than LF
and TAB removed, clipped to 4096 bytes. The owner is left out: a name stays
only where the notes wrote it.

```json
{"map":{"from":["id"],"title":["title"],"at":["when"],"text":["notes"]},
 "left_out":["owner"],
 "sample":[
  {"from":"T-12","title":"Stand-up notes","at":"2026-12-02T09:30:00Z",
   "text":"Done: export.\nNext: Ana ships Friday."},
  {"from":"T-13","title":"Ship the export","at":"2026-12-01T23:00:00Z","text":""},
  {"from":"T-9","title":"Budget","at":"2026-12-01T15:45:00Z",
   "text":"Caf\u00e9 costs\nstay flat."}]}
```

## Selection

Rows whose `when`, in UTC, is in [since, until). Fetch keeps the newest
`max_items` by that time then ID and prints them by ID (as text); map prints
records newest first, then by `from`, at most `max_records`.

## Never

Never writes, renames or deletes the export or anything else. Never opens
another file or folder. Never uses the network or runs a program.

## Secrets

```json
[]
```

## Failures

```json
{"file_missing":"The export file does not exist or cannot be opened.",
 "file_too_big":"The export file is larger than 4 MiB.",
 "not_utf8":"The export file is not UTF-8 text.",
 "bad_json_export":"The JSON export is not a list of objects.",
 "columns_changed":"The export no longer has the columns ID, Date, Title, Notes and Owner.",
 "duplicate_id":"Two rows of the export have the same ID."}
```
