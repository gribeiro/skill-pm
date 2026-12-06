# Source recipes

pm ships no integration for any particular service. A saved job reads a
**source**: a folder of files, or a small program an agent writes with you
(the design: [docs/spikes/skill-sources.md](../spikes/skill-sources.md)). The
recipes below are worked examples to start such a program from. Each is a
folder of the three files a source version holds, and each passes pm's own
checks as it is:

- `protocol.md`: what the input is and where, how it is reached, one item with
  a made-up sample, how items become records, the selection rule, what the
  program never does, its secrets by name and its failures. Written first, in
  words you can read and approve.
- `source.json`: the name, the kind of content, what it reaches, the secret
  names.
- `ingest.py`: the protocol as plain deterministic Python 3.9 code with the
  standard library only: `fetch` (the only step that gets a secret and
  reaches the input) and `map` (pure: items in, records out).

Beside them, `recipes/samples/NAME.json` holds a made-up input for each recipe:
what its test's fake serves, whose fetch gives exactly the protocol's sample
items. `tests/test_source_recipes.py` runs every recipe through the checks and
its fetch twice against those fakes.

Recipes are examples. Nothing in pm imports, lists or runs them; a source
exists only when someone proposes a copy (`pm source propose NAME --from
FOLDER`) and it is approved. To start from one, copy its folder, fill in the
place with the user (the constants at the top of `ingest.py`, the Input
section, `source.json`'s `reaches`), change the samples to match, and follow
[how to write a source](how-to-write-a-source.md).

## The recipes

| Recipe | Reads | Item, and the record it makes | Shows how to |
| --- | --- | --- | --- |
| [notes-file-headings](recipes/notes-file-headings/protocol.md) | One Markdown file of running notes, read-only. | One entry per `## YYYY-MM-DD ...` heading; `from` is the date and its number that day, `at` midnight UTC. | Read one file, split it into records, keep a stable `from` (not the line number), skip headings in code blocks. |
| [imap-folder](recipes/imap-folder/protocol.md) | One IMAP folder over TLS, with an app password. | One message: UIDVALIDITY and UID, INTERNALDATE, subject, first plain-text part; the sender left out. | Use a secret in fetch only; open the folder with EXAMINE; read with BODY.PEEK; skip large messages before downloading. |
| [apple-notes-folder](recipes/apple-notes-folder/protocol.md) | One folder of one Notes account, through the system script tool. | One note: id, name, created, body as HTML; the modified date left out. | Run one fixed read-only script through one function; turn HTML into text deterministically. |
| [apple-calendar](recipes/apple-calendar/protocol.md) | One named calendar, through the system script tool. | One event that is not all-day or repeating: uid and start, summary, end; the location left out. | Put two fields in `from`; build `text` from several fields; leave out a field on purpose. |
| [export-file](recipes/export-file/protocol.md) | One CSV or JSON file another tool writes. | One row by column name; the owner left out. | Map named columns; read times with no zone at an offset the user names, never the computer's zone. |

## What the checks cover, and what they do not

Every recipe passes, on its sample: the protocol's shape, conformance (map on
the sample items gives the sample records byte for byte), the left-out check
(changing a left-out field changes nothing) and the twice-run. In the test,
each fetch also runs twice against its fake with identical output, its items
have exactly the declared fields in the declared order, map runs twice on
them, and `pm source check-output` agrees. None has a hard flag of the code
listing (randomness, the clock, unsorted folder listings, the environment,
`eval` and the like, a mail-changing command, `select` without
`readonly=True`); the listing itself belongs to `pm source approve`, so the
test uses a stand-in that follows the design's list.

What no check proves, for these as for any source: that fetch reaches only the
place in Input, that it only reads, that the Never list holds, or that map
follows the prose for values unlike the sample. The test for each recipe adds
what a check cannot: the IMAP fake records every command (only CAPABILITY,
LOGIN, EXAMINE, UID SEARCH, UID FETCH with BODY.PEEK, LOGOUT), the script
tool fake records each call, and a guard ends the ingest on any other program,
connection or file write.

## Recipe by recipe

**notes-file-headings.** For notes kept in one long file. Text before the first
dated heading and sections under undated headings are skipped; the line
number is an item field only to show why it must be left out: it moves when an
entry above is edited.

**imap-folder.** The server, account and folder are constants; the app
password arrives on fetch's stdin as `secrets.password` and goes only to
LOGIN. Fetch searches with a day of padding either side (IMAP dates are whole
days in the server's zone), then compares INTERNALDATE exactly, parsed in the
code (imaplib's own helper uses the computer's zone). The certificate is
checked against the system's trusted authorities; the test points `CA_FILE`
at an authority it makes in its temp folder and serves the fake over TLS. The
folder name must be ASCII (IMAP's modified UTF-7 is not handled here).

**apple-notes-folder** and **apple-calendar.** The only program run is the
system script tool, through `run_script`, with one fixed JavaScript for
Automation script whose arguments arrive as `argv`. Notes and Calendar ask
the user once to allow automation; until then fetch fails with
`no_permission`. Repeating and all-day events are left out in this version:
a repeating event's occurrences share one uid and would need expanding.

**export-file.** For anything another tool can save as a file: a tracker, a
spreadsheet, a notes app's export. The column names and the offset for times
written without one are constants the user confirms. A `.json` path is read
as a list of objects with the same names.
