# Protocol: apple-notes-folder

## Input

The notes in the folder `Stand-up` of the Notes account `iCloud` on this Mac
(both made up; the writer puts the user's own). Only that one folder, not its
subfolders, and never a locked note.

## How it is reached

The ingest runs the system script tool, `/usr/bin/osascript -l JavaScript`,
once, with one fixed script that only reads: it finds the one account and the
one folder by name, asks for the notes created in the window, and returns for
each its id, name, creation and modification dates and body (Notes gives the
body as HTML). The first run asks the user to allow automation of Notes.

## One item

One note. `id` is the note's own identifier, `name` its title, `created` and
`modified` its dates in UTC as Notes gives them (with milliseconds), `body`
its HTML body clipped to 12,000 characters. Locked notes are skipped.

```json
{"fields":{"id":"string","name":"string","created":"string","modified":"string","body":"string"},
 "order":["created","id"],
 "sample":[
  {"id":"x-coredata://0D4C1A2B/ICNote/p101","name":"Stand-up 2026-12-01",
   "created":"2026-12-01T09:05:00.000Z","modified":"2026-12-01T09:40:12.345Z",
   "body":"<div><h1>Stand-up 2026-12-01</h1></div><div>Bo: review the plan&nbsp;</div><div><br></div><ul><li>Ana: ship <b>Friday</b></li></ul>"},
  {"id":"x-coredata://0D4C1A2B/ICNote/p102","name":"Stand-up 2026-12-02",
   "created":"2026-12-02T09:03:30.250Z","modified":"2026-12-02T09:03:30.250Z",
   "body":"<div>Done: export.</div><div>Cafe\u0301 &amp; menu.</div><style>p{}</style>"}]}
```

## Records

`from` is the note's id. `title` is its name on one line, runs of spaces
made one, in NFC. `at` is its creation time in UTC to the second (Notes'
milliseconds dropped). `text` is the body as plain text: each div, paragraph,
list item and heading starts a new line, each line break adds one, entities
are decoded, non-breaking spaces become spaces, styles and scripts are
dropped; then the text is put in NFC, trailing spaces cut from each line, runs of
blank lines made one, blank lines at the start and end removed, control
characters other than LF and TAB removed, clipped to 4096 bytes. The
modification date is left out: editing a note must not move it to another day.

```json
{"map":{"from":["id"],"title":["name"],"at":["created"],"text":["body"]},
 "left_out":["modified"],
 "sample":[
  {"from":"x-coredata://0D4C1A2B/ICNote/p102","title":"Stand-up 2026-12-02",
   "at":"2026-12-02T09:03:30Z","text":"Done: export.\nCaf\u00e9 & menu."},
  {"from":"x-coredata://0D4C1A2B/ICNote/p101","title":"Stand-up 2026-12-01",
   "at":"2026-12-01T09:05:00Z","text":"Stand-up 2026-12-01\nBo: review the plan\n\nAna: ship Friday"}]}
```

## Selection

Notes whose creation time is in [since, until). Fetch keeps the newest
`max_items` and prints them oldest first, by creation time then id; map prints
records newest first, then by `from`, at most `max_records`.

## Never

Never creates, edits, moves or deletes a note or folder, never opens a locked
note, never reads another folder or account, and never asks Notes for
attachments. Runs no other program and uses no network. Writes no file.

## Secrets

```json
[]
```

## Failures

```json
{"no_permission":"Notes automation is not allowed for this program yet; allow it in System Settings, Privacy and Security, Automation.",
 "folder_missing":"There is no single folder Stand-up in the Notes account iCloud.",
 "too_many_notes":"More than 1000 notes in the folder were created in the window.",
 "notes_failed":"Notes did not answer as expected."}
```
