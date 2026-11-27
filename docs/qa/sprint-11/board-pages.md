# QA Sprint 11: board pages, auto-refresh fixes, full pages suites

QA task: `qa-s11-board-pages`. Branch `pm/qa-s11-board-pages` (from
`squad/qa`, with main merged in; no product file changed).

**Main tested: `50a0db3`** (Merge pm/qa-fixes-s11-a). Tested on
2026-11-27. This main already has Sprint 12's peek follow-ups, header
641-1023 px, Insights, milestones and qa-fixes-s11-a (which fixed the two
board-core bugs `qa-bug-header-inbox-word-1280` and
`qa-bug-inbox-sprint-change-wording`); both are re-tested here, not
refiled.

Result: every delivered task in scope passes its done definition on the
board. One new P2 bug, next to settings-dialogs-still-put-the-primary-
button-fi ("reorder like the other dialogs"): the Models list's Remove
confirm still puts the confirming button first
(`qa-bug-models-remove-confirm-order`). The two qa-fixes-s10-a board bugs
are fixed, in every modal dialog. Every page x width x theme row and the
accessibility pass pass.

## How it was tested

- Harness: `scripts/qa/board_pages_qa.py` (Sprints 9 and 10), extended
  (the `Harness` API stays compatible for `s11_secrets_browser.py`):
  - the request assistant is always `tests/fake_assistant.py`
    (`Harness(fake_assistant=True)`) or a missing binary (the default):
    `PM_CLAUDE_BIN` is set for the run, so no real `claude` can start;
  - `Harness.view_size(width, height, theme, touch)`: any width (1280,
    1366, 1600) with a mouse or an emulated touch screen;
  - `seed_s11`: Sprint 10's seed plus QA bugs (a leaf, a qa+bug parent
    grouping one, a parent whose sub-task is done, a lone leaf), a merge in
    the closed sprint "Foundations" (so it has a roll-up), a milestone on
    the active sprint (so Settings > Milestones' Close asks first);
  - `button_rows(h)`: every Settings button row with a primary (or a
    confirm row's danger button), DOM and on-screen order;
  - `S11_PAGES` (Inbox, Settings > Milestones, Settings > Server) and
    `--s11` for the script's own sweep.
- Temp `PM_DB` / `PM_HOME` / `PM_SECRETS=file`, `BoardServer` on a free
  port (and a copy server for the auto-refresh restarts); the real DB and
  the board on 8765 were never opened, no model was called. `pm`
  subprocesses get the temp DB and no `PM_AGENT`.
- Widths 390x844 (phone, touch, 2x), 1024x768, 1440x900; 1280, 1366 and
  1600 where an item names them; touch emulation at 1366/1440/1600. Light
  and dark (`prefers-color-scheme`).
- Tests: `tests/qa/test_board_pages_s11.py` (new), and the full
  `tests/qa/test_board_pages.py`, `tests/qa/test_board_pages_s10.py`
  (updated, see below); `tests/qa/test_board_s11.py` (board-core's) run
  once, not edited.
- Probes kept: `python3 scripts/qa/s11_pages_probe.py OUTDIR WHAT...`
  (`tabs:PATH[:N]`, `tabto:PATH:SEL[:THEME]`, `js:PATH:EXPR`,
  `shot:PATH:W[:THEME[:touch]]`). Screenshots: the tests write to
  `$TMPDIR/pm-qa-s11-pages/tests` (the ones named here were looked at);
  the bug shot and one representative set are in
  `docs/qa/shots/sprint-11/pages/` (`python3 scripts/qa/s11_pages_copy_shots.py`).

## Full modules on main, once, before any change

On `50a0db3` with the test files as they were on `squad/qa`:

| Module | Result | Time |
|---|---|---|
| `test_board_pages.py` | **57 tests, FAILED (1 failure)**: `TestAccessibility.test_tab_order_squads` ("focus fell to <body> at Tab 24") | 209 s |
| `test_board_pages_s10.py` | **31 tests, OK** (no expected failures left) | 171 s |
| `test_board_s11.py` (board-core QA's, written on `41ed064`) | **27 tests, FAILED: 1 unexpected success, 1 expected failure** | 452 s |

No traceback other than the one failure. (The s10 run already used this
branch's harness, whose only change for it is `PM_CLAUDE_BIN` pointing at a
missing binary: none of its tests files a request.)

- `test_tab_order_squads`: **test-side, from an intended change**.
  board-closed-leftovers took the Sprint picker and Show closed off
  /squads (and `qa-bug-squads-direct-load-no-inbox`, still open, leaves out
  Inbox/Triage/Requests on a direct load), so the page has 24 Tab stops:
  the 25-Tab walk ran past the last one onto the browser's own UI
  (`<body>` in headless Chrome); the next Tab is back at the top (probe:
  `tabs:/squads:30`). `tab_check` now treats that as the wrap, as
  `test_board_pages_s10.py`'s walk does, and checks the next Tab comes
  back to the first stops (comment in the file).
- `test_board_s11.py`'s unexpected success:
  `Leftovers4.test_triage_and_inbox_words_agree_1280_to_1439`, the
  expectedFailure for `qa-bug-header-inbox-word-1280`, fixed by
  qa-fixes-s11-a (c6a59c8). Not a regression; the marker should go (with
  a comment naming the bug and c6a59c8). Not edited here (board-core QA's
  file, not a selector change); said on qa-s11-board-pages (comment #34).
  Its other tests, including the peek (changed by peek-follow-ups) and the
  header at 1024 px, pass on the newer main. Its expected failure is
  `qa-bug-squads-direct-load-no-inbox` (still open, correct).
- No expectedFailure was left in `test_board_pages.py` or
  `test_board_pages_s10.py` to turn into a normal test: qa-s10-report had
  already removed the markers of the two qa-fixes-s10-a bugs (their
  comments name the slugs and 973c47a). Both tests pass here.

## After the changes, on the same main (`50a0db3`)

| Module | Result | Time |
|---|---|---|
| `test_board_pages.py` | **57 tests, OK** | 211 s |
| `test_board_pages_s10.py` | **31 tests, OK** | 171 s |
| `test_board_pages_s11.py` (new) | **32 tests, OK (1 expected failure**, `qa-bug-models-remove-confirm-order`) | 471 s |
| `pm test` (`scripts/check.sh`: compile, changelog, logo, tests, smoke) | **PASS** | 93 s |

`test_board_pages_s11.py` skips cleanly without Chrome (`setUpModule`
raises `SkipTest`), uses a temp DB only, and runs the fake assistant.
Run: `python3 -m unittest discover -s tests/qa -t . -p 'test_board_pages_s11.py'`.

| Class | Tests | Covers |
|---|---|---|
| `SettingsDialogs` | 5 (1 expectedFailure) | settings-dialogs-...: model form (add, edit, key row), every Settings button row, the form at every width and theme; `qa-bug-models-remove-confirm-order` |
| `AskBoxTab` | 1 | Tab and Shift+Tab from Send stay in the Ask box |
| `HeaderWords` | 2 | Triage word at 1440 on three pages x both themes; the three words agree at 1024/1280/1366/1440/1600 mouse and 1440/1600 touch |
| `TouchHeader` | 1 (24 sub-tests) | plugin-test-...-touch-header-w (2) |
| `InboxFollowUps` | 4 | leaf QA bugs only, summary line (sprint started), sprint closed in its roll-up, the Activity link at 1440/1024/390 |
| `FeedNoise` | 4 | triage accept / duplicate, push / gc / push_failed / push_resumed, Inbox wording = feed (requests, sprint change), no run_transcript in the sheet |
| `RequestsPanel` | 4 | the-pm-can-miss-board-requests (filed tasks, instruction, failure; the panel at every width) |
| `AutoRefreshRetest` | 3 | the two qa-fixes-s10-a bugs: idle pages, typed text, the note inside every modal |
| `PageMatrixS11` | 2 | 11 pages x 3 widths x 2 themes (66 rows), three dialog states x 6 (54) |
| `AccessibilityS11` | 6 | Tab orders, Escape, Requests panel keyboard and AX, AX on the new pages, contrast |

## Per task

| Task | Result | What was checked | Bug |
|---|---|---|---|
| settings-dialogs-still-put-the-primary-button-fi | PASS for its items; FAIL for one other Settings confirm | Model form, Add a model: Close, Add model (no Test until saved); Edit: Test, Close, Save changes; the saved key's Replace: Cancel then Save key (a new model's key field has no key buttons: it is saved with Add model). DOM order equals on-screen order. At 390/1024/1440 x light/dark: Close, Add model, no layout problem (`s11-model-form-390-dark.png`). Compared with every other Settings row (`button_rows` over Project, Milestones with its editor and close confirm, Board, Models, Server, Plugins): the primary or confirming button is last everywhere (Add milestone; Cancel, Save; Cancel, Close anyway), **except the Models list's Remove confirm: Remove, Keep** (`s11-model-remove-confirm-1440-light.png`). Ask box: Tab and Shift+Tab from Send, 10 each: never on the page behind; the one stop outside is headless Chrome's browser-UI stop, the next Tab is back in the dialog. Triage word at 1440 (mouse) on /, /settings, /triage, light and dark: Triage, Inbox and Requests all show their words. | `qa-bug-models-remove-confirm-order` (P2) |
| plugin-test-depends-on-test-order-touch-header-w (2) | PASS | Touch emulation at 1366, 1440 and 1600, light and dark, on /, /settings, /inbox, /triage: one header row, the same height at the three widths (each page and theme), no sideways scroll (`s11-touch-header-1440-dark.png`). Part (1) is not board-visible (`pm test` passes). | - |
| inbox-follow-ups | PASS | (1) Failures and QA bugs lists the two open leaf bugs ("QA bug filed: Logo overlaps the menu" - a sub-task of a qa+bug parent - and "Sheet title clipped at 390"); neither qa+bug parent shows anywhere in the Inbox; the done leaf is counted as resolved in the summary line, not listed; `/api/inbox` has a `qa_bug` item per open leaf only (`s11-inbox-qa-bugs-1440-light.png`). (2) The summary line opens to "1 comment from the PM, 1 comment from a worker, 2 sprints started, 3 problems resolved and N tasks with routine updates in the last 7 days." and "Open the Activity feed": at 1440 it goes to / with the rail showing, at 1024 (dark) and 390 it opens the Activity drawer (`aria-expanded=true`); the project stays `demo`; the feed has rows (`s11-inbox-activity-link-1024-dark.png`). (3) Sprint started: no item of its own, counted in the summary line ("2 sprints started"); sprint closed: the closed sprint's roll-up's summary is the close sentence ("Foundations closed: N done ..."), which starts with the feed's sentence for the same event. | - |
| more-activity-feed-noise-and-the-inbox-wording-d | PASS | Activity rail at 1440 while the board polls: a triage item accepted through the board's own route (`POST /api/triage/demo/ID/accept`) adds one row ("... accepted ... from triage ..."), a duplicate one row, and the copied comment is still in the task's thread; a merge + push + gc adds one row (the merge, no "push"); a push_failed adds its row ("Push of main to origin failed ..."); push_resumed shows "Auto-push resumed". Task sheets of tasks with run_transcript events (`qa-transcript-outside`, `qa-transcript-kept`) list no transcript event. Inbox wording = feed: a request closed as planned then replied: its Inbox item's sentence is "The PM replied to request N" (followed by the-pm-can-miss's ". The PM replied" note), the feed's row the same; a task sent to you and moved from "Sprint 41" to "Sprint 42" in one write: the Inbox item reads exactly the feed's row, "Updated Move me between sprints: owner worker → you, Sprint 41 → Sprint 42", never "sprint Sprint 41" (re-test of `qa-bug-inbox-sprint-change-wording`, fixed in 12df0f7; for names without the word the feed says "sprint Board polish → Later", the rule `inbox_feed.change_list` copies). Seen next to it, filed to triage (#50): `pm request close` on a waiting request now writes a PM message, so the feed shows two rows ("Request N closed as planned" and "The PM replied to request N") for one command. | triage #50 |
| the-pm-can-miss-board-requests-the-assistant-alr (board side) | PASS | Requests filed with `POST /api/requests`, run by the fake assistant. Filed into a task (`planned`): the Requests panel row says "Filed 1 task ... The PM hasn't picked this up yet", the request's Inbox item says it too, `pm request list --open` lists it; after `pm request reply` the row says "The PM replied" and it leaves `--open` (`s11-requests-planned-waiting-1440-light.png`, `s11-requests-replied-1440-light.png`). An instruction (`[instruction]`): waiting until `pm request close --status answered`. A failed run (`[crash]`): "Failed: the assistant crashed", waiting on the PM, counted on the Requests button; `pm request ack` stops the waiting (the failure still counts on the button: it needs you, to retry). The panel at 1024/1440 x light/dark stays inside the window; on the phone the count is on the Ask the PM button. | - |

## qa-fixes-s10-a bugs re-tested

| Bug | Result | Test | How |
|---|---|---|---|
| `qa-bug-auto-refresh-idle-blocked-by-sprint-combo` | PASS (fixed) | `test_board_pages.py::TestBoardAutoRefresh::test_idle_reload_keeps_url`, `test_board_pages_s10.py::TestAutoRefreshIdle`, `test_board_pages_s11.py::AutoRefreshRetest::test_idle_pages_are_safe_to_reload`, `::test_typed_text_counts_until_emptied`, `::test_reload_note_inside_every_modal` | `safeReason()` is "" after the idle time on /, `/?q=shipping` (search from the URL), /settings, /settings/models, /settings/board, /settings/milestones, /triage, /inbox, /squads: script-filled fields don't count. Text typed into Settings > Milestones' Name counts ("typed") until emptied; a Project field typed then saved on change doesn't. After a server restart with a new build and each dialog closed, the idle page reloads itself. |
| `qa-bug-reload-button-inert-under-sheet` | PASS (fixed) | `test_board_pages.py::TestBoardAutoRefresh::test_reload_button_works_with_sheet_open`, `test_board_pages_s11.py::AutoRefreshRetest::test_reload_note_inside_every_modal` | The note moves into the open modal: the detail sheet, the command menu, New task and the Ask box; in each the Reload button is the element at its own centre (clickable), the note never takes the focus, the page doesn't reload while the dialog is open. In the sheet Tab reaches the button; text typed into Notes makes it say "Reloading now loses the text you typed." (`s11-reload-note-typed-1440-light.png`); the Ask box's draft (kept in sessionStorage) doesn't. Clicking Reload in the Ask box reloads. |
| `qa-bug-inbox-limit-not-validated` | n/a here | - | CLI (`pm inbox --limit`): qa-s11-cli. |

Also re-tested (qa-fixes-s11-a, not refiled): `qa-bug-header-inbox-word-1280`
PASS: with a mouse Triage, Inbox and Requests are all icons at 1024, 1280
and 1366 and all words at 1440 and 1600; with touch all icons at 1440, all
words at 1600 (`s11-header-words-1366-mouse.png`); and
`qa-bug-inbox-sprint-change-wording` PASS (above).

## Pages x width x theme

Checks per row: no sideways scroll, nothing off-screen, no clipped text,
no overlapping toolbar items, header one row at 1024 and up, no page
errors; screenshots looked at for the rows named and skimmed for the rest.
Pages from `test_board_pages_s11.py::PageMatrixS11::test_pages` (66 rows;
the Sprint 9 pages also from `test_board_pages.py::TestPageMatrix`), the
states from `::test_dialog_states`, `SettingsDialogs`, `RequestsPanel`.

| Page / state | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark |
|---|---|---|---|---|---|---|
| Board `/` | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Project `/settings` | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Board | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Models | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Plugins | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Milestones (Sprint 12) | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Server | PASS | PASS | PASS | PASS | PASS | PASS |
| Triage `/triage` | PASS | PASS | PASS | PASS | PASS | PASS |
| Inbox `/inbox` | PASS | PASS | PASS | PASS | PASS | PASS |
| Squads `/squads` | PASS | PASS | PASS | PASS | PASS | PASS |
| Squad `/squad/web` | PASS | PASS | PASS | PASS | PASS | PASS |
| Model form (Add a model) | PASS | PASS | PASS | PASS | PASS | PASS |
| Milestone editor | PASS | PASS | PASS | PASS | PASS | PASS |
| Ask the PM box | PASS | PASS | PASS | PASS | PASS | PASS |
| Requests panel | n/a (on the Ask the PM button: PASS) | n/a (PASS) | PASS | PASS | PASS | PASS |
| Models: Remove confirm | FAIL (order) | FAIL | FAIL | FAIL | FAIL | FAIL |

The Remove confirm row lays out fine at every width; FAIL is its button
order (`qa-bug-models-remove-confirm-order`, checked at 1440 light; the
order comes from the DOM, the same at every width).

## Accessibility

| Check | Result | Bug |
|---|---|---|
| Keyboard Tab order: Sprint 9's walks on /, /settings, /triage, /squads (with the wrap allowed, above); Sprint 10's on /settings and /settings/board; new on /inbox and /settings/milestones: every stop named and ringed, focus never lost; the Model form: preset buttons, Name, Model id, Base URL, the env switch, API key, On, Close, Add model (primary last in Tab order too). A date field takes several Tab stops (day, month, year); its ring shows on the field (probe `tabto`) | PASS | |
| Escape: closes the model form (focus back on Add a model), the milestone editor (focus back on its Edit), the Requests panel from inside it (focus back on Requests, `aria-expanded=false`); Sprint 9/10's (sheet, command menu, New task, Display, transcript viewer) pass | PASS | |
| Requests panel: Enter on Requests opens it (`aria-expanded=true`), focus on its first control; the panel is a region named "Requests", its button's name starts "Requests"; it is a disclosure, not a modal (Tab goes on to the page after its last control) | PASS | |
| `Accessibility.getFullAXTree`: no unnamed interactive node on /inbox, /settings/milestones, /settings/server, /settings/models with the form open, the Requests panel; Sprint 9's pass over every page and Sprint 10's over Settings > Board pass | PASS | |
| `scripts/contrast_check.py`: 640 pairs (320 light, 320 dark), 0 under the threshold | PASS | |

## Bugs filed

| Slug | Priority | What |
|---|---|---|
| `qa-bug-models-remove-confirm-order` | P2 | Settings > Models, Remove on a model: the confirm row reads "Remove, Keep", the confirming (danger) button first, unlike every other Settings confirm and dialog (milestones: Cancel, Close anyway; sprint updates: Cancel, Delete; dialogs: primary last). settings-dialogs-still-put-the-primary-button-fi asked to reorder "like the other dialogs". Also its question says "Its saved key is deleted too" for a model with no key. Screenshot: `docs/qa/shots/sprint-11/pages/s11-model-remove-confirm-1440-light.png`. Test: `test_board_pages_s11.py::SettingsDialogs::test_model_remove_confirm_keep_then_remove` (expectedFailure) |

Triage: #50 (`pm request close` on a request still waiting on the PM logs
a status change and a PM message "Closed as planned.": two feed rows, the
second reading "The PM replied to request N" though the PM wrote no reply).

## Not covered, or unsure

- The Ask box's Tab stop outside the dialog is headless Chrome's stand-in
  for the browser UI; a windowed Chrome was not tried.
- A sprint that closes with no merged tasks has no Inbox item at all (its
  close sentence lives only on a roll-up); inbox-follow-ups (3) left this
  to the user's reaction, so it is noted, not filed.
- The burn-up says "9 of 38 done" while the strip says "10/38" on this
  seed: the Sprint 9 fixture `qa-archived-old` has its done event moved 30
  days back (before its own task_add), which the burn-up replays in time
  order. Artificial data, not filed.
- Insights (`/insights`) and the 641-1023 px header are Sprint 12 work and
  were not checked here beyond the board pages they share.
