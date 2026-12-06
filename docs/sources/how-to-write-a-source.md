# How to write a source

For the agent that writes a source with the user. A source is three files
(`protocol.md`, `source.json`, `ingest.py`); the contract is in
[docs/spikes/skill-sources.md](../spikes/skill-sources.md), sections 2 to 4.
Start from the closest [recipe](recipes.md). Keep synthetic input and test
scripts in an optional `fixtures/` directory beside the three files. pm
leaves it in your author folder and never reads or executes its contents.
The digest covers the three version files.

## 1. Ask the user, then write the protocol first

Ask only what the user knows, with choices where you can, and never the
secret:

- **What and where.** Which file, folder, account and mailbox, notes folder or
  calendar, by its exact name. For a file: the full path.
- **How it is reached.** For an account: the server and port, and how they
  sign in (an app password made for this, never their main password). For an
  app: which one. For a file: which tool writes it and how often.
- **One item.** Ask them to describe one, or to make one up. Never ask them to
  paste a real message, note or event: the sample is made up.
- **What a record keeps and leaves out.** The title, the time a record is
  "at" (received, created, ended), what text goes in, what stays out (senders,
  places, owners) and why.
- **Which ones.** How far back, which time a window applies to, and for times
  written without a zone, which zone the user means.
- **What it must never do.** Confirm it only reads.

Write `protocol.md` from the answers, with the eight headings in order (Input,
How it is reached, One item, Records, Selection, Never, Secrets, Failures),
in plain words the user can read and approve. The JSON blocks are what pm
checks: the item fields and their order, a sample of one to five made-up
items, the map and left-out fields, the sample records map must give, the
secret names and the failures. Then write `source.json` and `ingest.py` to
match. If the secret is needed, the user enters it later with `pm source
secret NAME KEY` at their terminal; you only name it.

## 2. The ingest

- **fetch** reads the request on stdin (`since`, `until`, `max_items`,
  `secrets`), reaches the input, and prints `{"items": [...]}`: at most
  `max_items`, each with exactly the declared fields, sorted by the declared
  order. It is the only step that gets a secret or touches the input.
- **map** reads `since`, `until`, `max_records` and `items`, and prints
  `{"records": [...]}`. It is pure: no file, network, program or secret.
- A declared failure is `{"error": "REASON"}` with exit status 3. Use a
  source-specific name such as `bad_json_export`. pm reserves its fixed
  reasons, including `not_json`, `timed_out` and `printed_secret`. Let anything
  else fail with a non-zero status and no message: an exception's text can
  hold input or a secret.
- Python 3.9, standard library only, one file. Put the place (path, host,
  account, folder) in constants at the top, and name the same place in the
  protocol's Input and in `source.json`'s `reaches`. Use `host:port` for a
  network endpoint, `program:/absolute/path` for a program, a name for an
  app, and a path starting with `/`, `~/`, `./` or `../` for a file.
  The listing requires a host entry for network access and a program
  entry for process launches.
- Only reading calls: EXAMINE, not SELECT; BODY.PEEK, not BODY; read-only
  opens; a script that only reads. No `eval`, `exec`, shell or other
  program beyond the declared one.

## 3. Determinism: the same input gives the same bytes

pm compares two map runs on every read and two fetch runs at approval,
using hash seeds 0 and 1. Approval records the Python implementation and
full version. If pm switches interpreters, approve again to repeat the
live twice-read. These are the mistakes that break determinism:

| Mistake | Do instead |
| --- | --- |
| Dict or set order decides the output order. | Sort records yourself: newest first by `at`, then `from` in UTF-8 byte order. Print JSON with `sort_keys=True`. |
| A folder listing in the order the system returns. | `sorted(os.listdir(...))`, or no listing at all when one file will do. |
| The clock: `datetime.now()`, `today()`, "the last 7 days" counted in code. | Use `since` and `until` from the request; they are the window. |
| Time zones: naive datetimes, `time.localtime`, imaplib's `Internaldate2tuple`. | Parse offsets yourself, convert to UTC, print `...Z`. A time written without a zone is read at the offset the protocol names, never the computer's zone. |
| Locale: month and day names from `strftime("%b")` or `%a`, sorting with `locale.strxfrm`. | Format numbers yourself (`"%04d-%02d-%02d"`), month names from a fixed list, sort by code point or bytes. |
| Trailing whitespace, CRLF and CR line ends, blank lines at the ends. | Normalise in map, the same way every time, and say so in Records. |
| Unicode: the same letter in two forms (`é` as one or two code points). | `unicodedata.normalize("NFC", ...)` before comparing, clipping or printing. |
| Clipping text in the middle of a character. | Clip the UTF-8 bytes, then decode with `errors="ignore"`. |
| Randomness, `uuid`, `hash()` or `id()` in output or order. | Ids come from the input: a uid, a path, a date and a number. |
| A `from` that changes when nothing it names changed (a line number, a position). | Build `from` from what stays: an id the input gives, or a date and its count. |
| Reading a left-out field "just to filter". | A field map uses goes in `map`; a field in `left_out` must not change the output. Filter in fetch instead, or declare it. |

## 4. Test it

1. Write a fake for the input in your temp folder: a file with made-up
   content, an IMAP server on 127.0.0.1, a fake program the ingest runs
   instead of the real one (put the program's path in a constant so the test
   copy can point it at the fake). Never test against the user's account,
   mail, notes, calendar or Keychain.
2. Run fetch twice on the fake and compare the bytes. Run map twice on what
   fetch printed and compare.
3. Check each step's output against the protocol without running anything:
   `pm source check-output --from FOLDER --mode fetch --file fetch.json`, then
   `--mode map --file map.json`. It prints counts or a reason with the
   one-based index and field when available, such as `bad_item 1 title`.
   Use `--status 3` to validate a declared error reply. Use
   `--secret-file PATH` with a made-up secret in a UTF-8 file to test
   `printed_secret`. The scan uses the exact file contents, including any
   trailing newline.
4. Propose the folder: `pm source propose NAME --from FOLDER` runs the protocol
   checks, compares two maps, varies each left-out field several ways,
   then checks a narrow window and `max_records=1` separately.
   `tests/test_source_recipes.py` does all of this for the recipes: read it
   for the fakes.

## 5. What to put in the sample

- One to five made-up items, sorted by the declared order, that exercise every
  rule in Records: a CRLF, trailing spaces, a decomposed accent, an extra
  space in a title, an empty field, two items with the same time if `from`
  must break the tie.
- The records map gives for them, newest first then by `from`, written by
  hand from the prose: if map disagrees, one of them is wrong.
- A value in each left-out field, so the left-out check has something to
  change.
- Made-up names, addresses, ids and paths only (`example.com`), never the
  user's real ones.

## 6. What the checks cannot prove

A program can read the clock and produce the same bytes twice. Only the code
listing stands between a clock read and approval, and indirect calls can
escape the listing. Two hash seeds catch some order dependence. Use multiple
sample records at different times so the window and limit probes have
something to exclude. The sample cannot prove that every input behaves as
described, that fetch stays within its declared reach, or that it is read-only.
