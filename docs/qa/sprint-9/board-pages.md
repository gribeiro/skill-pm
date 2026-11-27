# QA Sprint 9: board pages, plugins UI and accessibility

QA task `qa-s9-board-pages`. **Main sha tested: 0e5eaaf** (merged into
`pm/qa-s9-board-pages`; includes the header icons for Inbox, Triage and
Requests).

Result: 12 of 13 delivered surfaces pass; **board-settings fails** (Board
section lacks density / prefs API). 40 of 42 page x width x theme rows pass;
the 2 failures are `/squad/web` at 390 px. Accessibility passes.
`tests/qa/test_board_pages.py`: 55 tests, OK (2 expected failures, one per
bug filed).

## How it was tested

- `scripts/qa/board_pages_qa.py` (stdlib) builds a throwaway world in one
  temp dir: `PM_DB`, `PM_HOME`, `PM_SECRETS=file`, a small git repo named
  like the project (an open branch with 2 commits, a merged and deleted
  one), fixture transcript JSONL files (one that grows while the page is
  open, one deleted, one archived, three pointing outside: a file in the
  repo, a symlink, `/etc/hosts`), triage items, sprint updates, models (one
  with a stored key), an old done task past the archive period, and a
  sample plugin `qa-probe` in the temp plugins dir (a GET and a POST route,
  a board module with a command, a detail section, a card chip and a
  Settings section, and a `pm qa-probe` command). It serves that DB with
  `pmtool.server.BoardServer` on a free port, plugins mounted, and drives
  headless Chrome over CDP with the client from `scripts/board_shots.py`.
- `tests/qa/test_board_pages.py` (unittest, skips without Chrome) drives
  real clicks, taps and key presses, then checks the DOM, the HTTP API and
  the DB. Run from the repo root:
  `python3 -m unittest discover -s tests/qa -t .` (about 3.5 minutes).
- `python3 scripts/qa/board_pages_qa.py --out DIR` shoots every page at
  390 / 1024 / 1440 px in light and dark and writes `results.json`.
- board-auto-refresh runs against a second server started from a **copy**
  of the `pmtool` package in the temp dir; only the copy's static files are
  changed. The repo's own static files are never touched.
- Never the real DB, the Keychain, or the live board on port 8765.
- Every page and feature state was also looked at in its screenshot.

## Delivered tasks

| Task | What was checked (main path; edge case) | Result | Bug |
|---|---|---|---|
| board-settings | Gear button and G then S open /settings; Base branch typed + Enter shows "Saved", DB updated, event with `source: local-board`; auto-push / auto-merge each have a one-line "On: ..." effect; Server section shows DB path, port, build, read-only. Edge: Workers at once = 0 shows the server's error inline, `aria-invalid`, DB unchanged. **Board section has only Theme and Show closed sprints, kept in localStorage: no density, nothing through the prefs API** | **FAIL** | qa-bug-settings-board-no-density (P0) |
| board-model-form | Add a model: provider picker shows only that provider's fields (command: Command, no Base URL/key; OpenAI: Base URL + key); key field `type=password autocomplete=off`; says where the key is stored ("a private file on this machine"); after saving shows "Key saved, ends in Lmno"; the key is not in the DOM, input values, localStorage, sessionStorage, URL, `GET /api/models`, the DB or its WAL. Edge: duplicate name gives the inline error; Use for workers sets the project's worker model, then Remove is refused with the reason (in use by demo); Escape closes the form and focus returns to Add a model | PASS | |
| triage-inbox (Triage page) | Header count = new items; select a row, key 1 opens Accept prefilled, Ctrl+Enter creates a backlog task, item `accepted`, header count drops. Edge: key 2 then submit with no reason shows the error and changes nothing; Escape closes; key H snoozes (`snoozed` in DB) | PASS | |
| task-comments | Thread in time order mixed with status changes, run start and the review verdict; Ctrl+Enter adds a comment as `you` (DB) and clears the box; only your own comments have Edit/Delete. Edge: `<img onerror>` text is shown as text, no element, no script run | PASS | |
| task-git-links | Card chips "2 commits" and "merged <sha>"; Code section: branch, "2 commits ahead of main", commit list, diff stat, copyable `git` command; merged task shows its merge commit. Edge: a branch that doesn't exist says "doesn't exist yet"; a task whose branch is `--output=/tmp/qa-pwn` is answered without running git with it (no file written, no commits) | PASS | |
| agent-transcripts | Transcript chip opens the full-height viewer; "Live" state; lines appended to the JSONL while open show up; scrolled up (mouse wheel), new lines don't move the view and "Jump to latest (N new)" appears; tool rows expand; Escape closes. Secrets (OpenAI key, GitHub token, Bearer header, `.env` value, the model key) are masked in the page and in the API, also with every row expanded. API pagination (`limit`, `more`, `next`). Edge: paths outside the recorded file (a repo file, a symlink, `/etc/hosts`, `..` in the slug or run) never return content; a deleted temp file says `missing` with a clear line in the sheet; a finished run's compacted copy is served (`archived`) | PASS | |
| task-templates (UI) | New task form: Template select lists bug, feature, board-feature, spike, follow-up; choosing spike fills Detail with its skeleton (with "Done when"), sets priority P2, selects the first `[[blank]]` so typing replaces it, the help says the title gets "Spike:"; created task is "Spike: Attachments storage" with label `spike` and the typed text in its detail. Edge: Detail already typed: asks first; "Keep my detail" keeps the text and the select | PASS | |
| sprint-updates (UI) | Strip shows the latest update with its health ("At risk" + text, "2 updates"); clicking opens the history popover (2 items, `aria-expanded=true`); posting Off track + text with Ctrl+Enter stores it (`you`, `off-track`) and the strip shows it. Edge: Escape closes the popover and focus returns to the strip line | PASS | |
| task-auto-archive (UI) | Done lane hides the 30-day-old done task and says "1 archived" with Show; Show brings it back, Hide hides it; a recent done task stays. Edge: searching its title doesn't find it until "Include archived" is ticked; the command menu still finds it and its sheet carries the Archived badge | PASS | |
| board-auto-refresh | Copy server: a static file changed with no restart gives the "out of date; run pm serve --ensure" banner (no reload); restarted with the new build while idle, the page reloads itself keeping the URL and the banner is gone; with the detail sheet open it does not reload but shows "A new version of the board is ready. Reload", and the button reloads | PASS | |
| plugins-board | Sample plugin in a temp plugins dir: `GET /api/x/qa-probe/ping` answers; its module mounts once; card chip on its task; detail-sheet section; command-menu command runs and calls the plugin route; `pm qa-probe --json` works (PM_AGENT dropped from the child env); Settings > Plugins lists it with its section; turning it off removes its section, chip and route, on again restores it. Edge: `..`, `%2e%2e`, `%2f` paths under `/x/qa-probe/` never serve plugin.py or the DB | PASS | |
| /squads | Cards for core, web and No squad with counts, running tasks and escalations; summary "2 squads · ..."; Open board on web goes to /squad/web | PASS | |
| /squad/<name> | /squad/web shows only web's tasks (every card checked in the DB). Edge: /squad/nope shows no cards, names the squad, no page error. **At 390 px the collapsed sprint strip cuts the sprint name to "B.."** | **FAIL** (390 only) | qa-bug-squad-strip-sprint-name-390 (P2) |

Feature states (detail sheet thread and Code section, transcript viewer,
sprint update popover, triage Accept form, model form, New task with a
template) were also opened at 390 px (taps) and 1024 px in dark, checked
for layout problems and looked at: all PASS.

## Pages x width x theme

Checks per row: no sideways scroll, nothing off-screen, no clipped text, no
overlapping siblings in toolbars, header on one row at 1024 and up, no page
errors; then the screenshot was looked at. Settings = `/settings`
(Project), Models = `/settings/models`, Plugins = `/settings/plugins`.

| Page | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark |
|---|---|---|---|---|---|---|
| Board `/` | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings `/settings` | PASS | PASS | PASS | PASS | PASS | PASS |
| Models `/settings/models` | PASS | PASS | PASS | PASS | PASS | PASS |
| Plugins `/settings/plugins` | PASS | PASS | PASS | PASS | PASS | PASS |
| Triage `/triage` | PASS | PASS | PASS | PASS | PASS | PASS |
| Squads `/squads` | PASS | PASS | PASS | PASS | PASS | PASS |
| Squad `/squad/web` | FAIL qa-bug-squad-strip-sprint-name-390 | FAIL qa-bug-squad-strip-sprint-name-390 | PASS | PASS | PASS | PASS |

## Accessibility

| Check | Result | Bug |
|---|---|---|
| Keyboard Tab order (25 Tabs from the top) on `/`, `/settings`, `/triage`, `/squads`: focus never falls to `<body>`, every stop has a name and a visible focus ring | PASS | |
| Escape closes the detail sheet (focus back on the card title), the command menu, New task, the transcript viewer, the model form, the triage forms, the sprint update popover (focus back on its button) | PASS | |
| Accessible names and roles (`Accessibility.getFullAXTree`) on every page above and the open detail sheet: no unnamed button, link, textbox, checkbox, radio, combobox, tab or dialog; a `main` landmark on each page; the sheet is a `dialog` | PASS | |
| `scripts/contrast_check.py`: 542 pairs (271 light, 271 dark), 0 under the threshold | PASS | |
| Shortcut keys: G then S (Settings), 1 / 2 / H on Triage, Ctrl+K, Ctrl+Enter in comments, sprint updates, triage forms | PASS | |

## Bugs filed

| Slug | Priority | What |
|---|---|---|
| qa-bug-settings-board-no-density | P0 | Settings > Board has no density (or other display preferences) and does not save through the prefs API, as board-settings' done definition asks. Screenshot: `docs/qa/shots/sprint-9/pages/settings-board-1440-light.png` |
| qa-bug-squad-strip-sprint-name-390 | P2 | On `/squad/<name>` at 390 px the collapsed sprint strip shows the sprint name as "B..". Screenshot: `docs/qa/shots/sprint-9/pages/squad-web-390-dark.png` |

Sent to triage (not a bug): the detail sheet asks `/api/transcript/...` for
every task and gets a 404 for tasks without runs, which Chrome logs as a
console error each time (handled, nothing breaks).

## Notes for the next run

- Headless Chrome marked the page hidden after an Escape key press, which
  pauses the board's polling ("paused"); the harness turns on focus
  emulation so the page behaves like a foreground tab. Not a product bug.
- CDP calls have a 45 s deadline and native JS dialogs are recorded and
  dismissed, so a stuck page fails a test instead of hanging the run.
- Screenshots: the bug shots and one representative set (every page at
  1440 light) are in `docs/qa/shots/sprint-9/pages/`; the full set is
  written to `<tmp>/pm-qa-s9-pages/` by the tests and the script.
