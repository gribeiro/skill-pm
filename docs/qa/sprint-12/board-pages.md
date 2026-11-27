# QA Sprint 12: board pages (milestones, settings, sprint updates), full pages suites

QA task: `qa-s12-board-pages`. Branch `pm/qa-s12-board-pages` (from
`squad/qa`, with main merged in: main was already in it; no product file
changed).

**Main tested: `2f4b40a`** (Merge pm/board-leftovers-6). Tested on
2026-11-27.

Result: Settings > Milestones, the strip's milestone line, sprint updates,
plugin pages, every Settings button row and every Settings write with the
write token pass at 390/1024/1440 in both themes. The Sprint 11 bug
`qa-bug-models-remove-confirm-order` is **fixed** (Keep, Remove; the key
wording only for a model with a key). Six bugs filed: one P0 (the Sprint
pickers group by status, not by milestone, as sprint-milestones' done
definition says), one P1 (phone lane tabs missing after Board from a page
opened by its URL) and four P2. The three earlier pages modules pass in full
on this main without a change.

## How it was tested

- Harness: `scripts/qa/board_pages_qa.py` (unchanged; its `api()` sends the
  write token), plus:
  - `scripts/qa/s12_pages_lib.py`: `seed_s12` = Sprint 11's pages seed plus
    "Pages beta" holding the closed sprint Foundations and the active Board
    polish (1 of 2 closed, 14 of 42 tasks done), "Q1 platform" with a target
    in the past (overdue) and the planned Later, Platform 1 (2 tasks, 1 done)
    and Platform 2, "Spare milestone" (no sprints), "Shipped launch"
    (closed); the example plugin `hello` (examples/plugins/hello) installed
    and enabled in the temp PM_HOME. `WRITES_JS`, a `fetch` wrapper installed
    before the board's modules, records every non-GET request and its status
    (api.js's 403-then-retry shows as two entries). `contrast()` computes the
    WCAG ratio of every text element inside given roots against its blended
    background, in the page as drawn.
  - `scripts/qa/s12_pages_probe.py` (`js:`, `shot:`, `tabs:`, `py:FILE`),
    `scripts/qa/s12_pages_copy_shots.py`.
- `PM_DB`, `PM_HOME`, `PM_SECRETS=file` in a temp dir, `BoardServer`
  in-process on a free port, `CopyServer` (a copy of pmtool in its own
  process on the same temp DB) for the restarts, the fake assistant; `pm`
  subprocesses get the temp DB. The real DB and the board on 8765 were never
  opened, no model was called. **HOME was not changed** for Chrome: the
  pages harness never did, and qa-s12-board-core found headless Chrome on
  this Mac never loads a page under a temp HOME; temp HOME was not tried
  again here.
- Widths 390x844 (phone, touch, 2x), 1024x768, 1440x900 (1920 for the plugin
  link); light and dark (`prefers-color-scheme`).
- Screenshots: the tests write to `$TMPDIR/pm-qa-s12-pages/tests`; the bug
  shots and one per new surface are in `docs/qa/shots/sprint-12/pages/`
  (cropped to the element, named surface-width-theme).

## Earlier pages modules on main, once, before any change

On `2f4b40a`, the files as they are on `squad/qa`
(`scripts/qa/run_modules.py`, one module at a time):

| Module | Result | Time |
|---|---|---|
| `test_board_pages.py` | **57 tests, OK** | 820 s (ran while the probes below ran; 190 s alone in qa-s12-token-helpers) |
| `test_board_pages_s10.py` | **31 tests, OK** | 166 s |
| `test_board_pages_s11.py` | **32 tests, OK** (no expected failure: qa-s12-token-helpers removed the marker of `qa-bug-models-remove-confirm-order`) | 385 s |

No traceback, BrokenPipe or ConnectionReset in the logs. No test-side
failure from Sprint 12's intended changes, so none of the three files is
modified.

## The new module

`tests/qa/test_board_pages_s12.py`, on `2f4b40a`:

| Run | Result | Time |
|---|---|---|
| final | **29 tests, OK (expected failures=6)**: the six filed bugs, each failing on its own `[bug]` check; no traceback in the log | 379 s |
| `pm test` (`scripts/check.sh`: compile, changelog, logo, tests, smoke) | **PASS** | 127 s |

Its expected failures use `known_bug(slug)` instead of a bare
`expectedFailure`: only an assertion that carries the bug's own `[bug]`
message counts as the expected failure; a timeout or error before it is
printed and turns into an unexpected success, so the module fails instead of
hiding a broken test (this caught one: two restart tests shared
`CopyServer`'s copy dir, fixed in the test). `run_modules.py`'s summary line
counts "expected failures" as failures too; read the log's last line.
The module skips without Chrome and uses temp DBs only.

| Class | Tests | Covers |
|---|---|---|
| `MilestonesSettings` | 5 | sprint-milestones (Settings), board-leftovers-6 (Move up/down), insights-milestones-leftovers (7) |
| `MilestonesOnTheBoard` | 4 (1 known bug) | sprint-milestones (strip line, pickers); `qa-bug-sprint-picker-not-grouped-by-milestone` |
| `SprintUpdates` | 4 (1 known bug) | sprint updates on the strip; `qa-bug-sprint-update-popover-stays-open-after-ta` |
| `ModelsRemoveConfirm` | 2 (1 known bug) | re-test of `qa-bug-models-remove-confirm-order`; `qa-bug-model-remove-confirm-no-escape` |
| `SettingsButtonOrder` | 1 | every Settings row and confirm |
| `SettingsWritesToken` | 3 (1 known bug) | every Settings write with the token, the restart; `qa-bug-settings-write-offline-says-failed-to-fet` |
| `PluginPages` | 5 (2 known bugs) | board-leftovers-6 plugin pages; `qa-bug-phone-lane-tabs-missing-after-page`, `qa-bug-skip-link-on-pages-without-board` |
| `AccessibilityS12` | 3 | Tab order, AX names, contrast of the new pages |
| `PageSweepS12` | 2 | 13 pages x 6 (78 rows), 4 states x 6 (24 rows) |

## Per task

| Task | Result | Widths / themes | What was checked | Bug |
|---|---|---|---|---|
| sprint-milestones | **FAIL on one done-definition item** (picker grouping); the rest PASS | 390, 1024, 1440 x light, dark | Below. | `qa-bug-sprint-picker-not-grouped-by-milestone` (P0) |
| insights-milestones-leftovers (pages items: (7), (2)) | **PASS** | 1440 light (flows), 390/1024/1440 x both (list, plugin page) | (7) Move up/down and Add a sprint / Remove in Settings > Milestones (below). (2) plugin pages: `board.page()`, `board.navLink()`, the shared hide rule (below). (1), (3), (4), (5) are board-core's; (6), (8) cli's. | - |
| sprint updates on the strip | **PASS** (one P2 a11y bug) | 390, 1024, 1440 x light, dark | Below. | `qa-bug-sprint-update-popover-stays-open-after-ta` (P2) |
| board-leftovers-6 (UI items) | **PASS** for its items; one P1 found next to them | 390/1024/1440 x both; 1920 | Plugin pages and nav link, the phone lane tabs hidden on the page (c88e468), milestone move (below). The folded links' Tab order and durShort are board-core's (PASS there). | `qa-bug-phone-lane-tabs-missing-after-page` (P1), `qa-bug-skip-link-on-pages-without-board` (P2) |
| qa-bug-models-remove-confirm-order (re-test) | **PASS (fixed)**; Escape filed | 390, 1024, 1440 x light, dark | Below. | `qa-bug-model-remove-confirm-no-escape` (P2) |
| Settings dialogs and confirms: button order | **PASS** | 1440 light (all rows); 390/1024/1440 x both (model form in Sprint 11's module, milestone editor and confirm, model and update confirms here) | Below. | - |
| Settings writes with the write token, and a restart | **PASS** (one P2 for the server-down wording) | 1440 light | Below. | `qa-bug-settings-write-offline-says-failed-to-fet` (P2) |
| Accessibility of new or changed pages | **PASS** except the three a11y bugs above | 1440 light (Tab, AX); light and dark (contrast) | Below. | (above) |
| Pages sweep | **PASS** | 390, 1024, 1440 x light, dark | 102 rows, no problem (below). | - |

### sprint-milestones

- **Settings > Milestones vs the CLI**: every row's progress words and
  percentage equal `pm milestone list --json` formatted the page's way
  ("1 of 2 sprints closed · 14 of 42 tasks done", 33%; "0 of 3 sprints
  closed · 1 of 6 tasks done", 17%; "0 of 0 sprints closed · 0 of 0 tasks
  done", "no tasks"), the API's `tasks` and `sprint_counts` equal the CLI's,
  the list order is the CLI's (open first, by position), each row's sprints
  are the CLI's with their status, the closed one has the Closed badge, the
  overdue one says "Overdue: target was Nov 1, 26 days ago" in the overdue
  style. Checked again after the flows below changed them.
- **Add**: Add milestone adds it, focus back in Name; an empty name says
  "Name the milestone first." with `aria-invalid` (a 400, as designed).
  **Edit**: Cancel, Save; Escape closes the editor with focus back on its
  Edit; Save renames. **Close** with an open sprint asks inline: "Pages beta
  still has 1 open sprint: Board polish. Close the milestone anyway?" with
  Cancel, Close anyway, focus on Close anyway; Escape cancels with focus back
  on Close; Close anyway closes it (focus on Reopen); **Reopen** (focus on
  Close); a milestone with no open sprint closes without asking.
  (`milestone-confirm-1024-dark.png`)
- **Move up / Move down** (board-leftovers-6): by keyboard (Enter on the
  focused button) the row moves one place, focus stays on the same button
  (or on Move up when it became the last open row and Move down is gone),
  `#announcer` says "Moved milestone QA move B to place N of M" (its place
  among the open ones); the order equals `pm milestone list`; the first open
  row has no Move up, the last no Move down; closed rows get their own Move
  buttons among the closed ones (not moved here).
- **A sprint in and out**: Add a sprint lists the project's other sprints
  ("Platform 2 (planned), now in Q1 platform"); adding moves it (the CLI
  agrees), Remove takes it out.
- **Strip line** at 390/1024/1440 x both: "Milestone Pages beta · 1 of 2
  sprints closed · 14 of 42 tasks done 33%", the name links to
  `/settings/milestones?project=demo` (followed), a progressbar with
  "14 of 42 tasks done, 33%", inside the window (390: in the unfolded strip).
  Picking Platform 1 shows Q1 platform with the "Overdue: target was ..."
  badge. (`strip-milestone-390-dark.png`, `strip-overdue-1440-light.png`)
- **Pickers**: the header's, the detail sheet's and New task's Sprint
  pickers show each sprint's milestone as a second line ("Milestone: Pages
  beta"), and typing "Q1 plat" finds Later, Platform 1, Platform 2. **But
  they group by status** (Active, Planned, Closed), not by milestone, while
  the done definition says "the sprint picker groups by milestone" (and `pm
  sprint list` does): `qa-bug-sprint-picker-not-grouped-by-milestone` (P0
  only by the rule for a done definition not met; README and
  changes/sprint-milestones.md describe the second line, so the PM may
  accept it as the design). (`sprint-picker-1440-light.png`)
- Every width and theme: the list, the editor (Cancel, Save) and the close
  confirm (Cancel, Close anyway, in reading order at every width): no
  overflow, nothing clipped, no page error.
- Seen, not filed (triage #54): after Reopen the row stays among the closed
  ones for about a second, then jumps to its place.

### Sprint updates on the strip

- Open the line: popover "Updates on Board polish", focus in the text box,
  `aria-expanded=true`. Empty Post: "Write the update first." with
  `aria-invalid`. Off track + two lines: the line reads "Off track · QA: the
  pages slipped. · You · just now · 3 updates", its label "Sprint update:
  Off track. ...", `#announcer` "Update posted: Off track", the history
  keeps the line break, `GET /api/sprint-updates` has it as `you`.
- Delete on your own update asks inline: "Delete this update?" Cancel,
  Delete (danger last), focus on Cancel; Cancel restores Delete (focus on
  it); Delete removes it (focus on History, "Update deleted"). The PM's
  updates have no Delete. Escape closes the popover, focus back on the line,
  `aria-expanded=false`. Writes: POST 201, DELETE 200.
  (`update-delete-confirm-1440-light.png`)
- 390/1024/1440 x both, with the delete confirm open: the popover inside the
  window, Cancel then Delete, no layout problem. On the phone the folded
  strip shows only the badge (`aria-label` "Sprint health: At risk"), and
  the command menu's "Post a sprint update…" opens the popover with focus in
  the box.
- **Bug (P2)** `qa-bug-sprint-update-popover-stays-open-after-ta`: Tab past
  Post update leaves the popover but it stays open over the page while focus
  walks the header (Shift+Tab out closes it).
  (`update-pop-tab-out-1440-light.png`)

### Plugin pages (board-leftovers-6, insights-milestones-leftovers (2))

- `/hello` opened by its URL at 390/1024/1440 x both: the page with its h2
  "Hello" (focused), the title "(17) Hello · ServicePM", the body from the
  plugin; the board, filter row, sprint strip, Needs you, new-task button
  and (on the phone) the lane tabs hidden; the header link has
  `aria-current=page`; no overflow; text contrast passes in `.plugin-page`
  and the header; no page, console or network error; no unnamed AX node.
- At 1920 the "Hello" link shows on the board; it opens /hello (focus on the
  heading, `aria-current=page`) and Board brings the board back (no
  `view-plugin`). At 1024 there is no room: the link is hidden, the header
  still one row, and the command menu's "Go to Hello" leads there.
  Board -> Hello -> Back on the phone: the lane tabs are back.
- **Bug (P1)** `qa-bug-phone-lane-tabs-missing-after-page`: on the phone,
  open /hello by its URL (or /inbox, /insights, /settings) and tap Board:
  no lane tabs until a reload (`#lane-bar` stays `hidden`).
  (`phone-no-lane-tabs-390-light.png`)
- **Bug (P2)** `qa-bug-skip-link-on-pages-without-board`: "Skip to In
  progress" (`#skip-board`, `href=#board`) is the first Tab stop on /hello,
  /insights, /settings/*, /inbox and /triage, where the board is hidden; it
  leads nowhere. (`skip-link-hello-1440-light.png`)
- Not checked in the browser: the plugin's G then Y and Y keys (they open a
  native `alert`), and the "Page not available" note (only for a declared
  page whose plugin fails to mount; an undeclared path is a server 404 and a
  disabled plugin's page too, as cli.md found).

### qa-bug-models-remove-confirm-order (re-test)

**Fixed.** At 390, 1024 and 1440 in light and dark, for local-llama (no key)
and gpt-qa (a saved key): the confirm row reads **Keep, then Remove** in the
DOM and on screen (Remove the only danger button), focus lands on Keep, Keep
closes the row with focus back on the row's Remove, nothing is removed. The
question is **"Remove local-llama?"** for the model with no key and
"Remove gpt-qa? Its saved key is deleted too." for the one with a key.
Remove on a model with a key (qa-new, added in the flow) removes it (DELETE
200), focus on Add a model. (`model-remove-nokey-1440-light.png`,
`model-remove-key-390-dark.png`) Also passes in Sprint 11's module
(`SettingsDialogs.test_model_remove_confirm_keep_then_remove`, no marker).

**Bug (P2)** `qa-bug-model-remove-confirm-no-escape`: Escape on that row
does nothing (Settings > Milestones' confirm and editor, the model form and
the sprint updates popover close on Escape).
(`model-remove-escape-1440-light.png`)

### Settings button order

`button_rows` over Models (Add a model form: Close, Add model; Edit: Test,
Close, Save changes; the Remove confirm: Keep, Remove), the key field's
Replace (Cancel, Save key), Milestones (Add milestone; the editor: Cancel,
Save; the close confirm: Cancel, Close anyway), Project, Board, Server and
Plugins: the primary or confirming button is last everywhere and the DOM
order is the order on screen. The sprint updates delete confirm: Cancel,
Delete.

### Settings writes with the write token

Recorded by the page's own `fetch` (every write and its status); every one
answered 2xx, **no 403 in any flow**:

| Flow | Writes |
|---|---|
| Models | `POST /api/models` 201 (with a key), `PUT /api/models/qa-token/key` 200, `POST /api/models/qa-token` 200 (edit), `PUT .../key` 200 (Replace), `DELETE /api/models/qa-token` 200 |
| Milestones | `POST /api/milestones/demo` 201, `POST .../<id>` 200 (edit), `.../move` 200, `POST /api/sprint-milestone/demo` 200 x2, `.../close` 200, `.../reopen` 200 (and the designed 400 for an empty name and 409 before the close confirm) |
| Board prefs | `PUT /api/prefs` 200 x9 (Show closed, Activity rail, burn-up fold on/off, density, theme) |
| Plugins | `PUT /api/plugins/qa-probe` 200 x2 |
| Project | `POST /api/projects/demo` 200 x2 (goal, archive days; `pm project show` agrees), `POST /api/secret-check` 200 |
| Sprint updates | `POST /api/sprint-updates/...` 201, `DELETE .../<id>` 200 |

**After a server restart with the page open** (same build, a new token):
the page does not reload (same build), typed text in Add a milestone and an
open milestone editor are kept; the next write (Add milestone, the editor's
Save, Add model on Settings > Models, a Settings > Board switch) is refused
once with 403 and api.js retries it with the new token: 201/200, the change
is stored, the `<meta>` token is the new one. The only console lines are
the browser's own log of those 403s and of the refused connections while
the server was down.

**Bug (P2)** `qa-bug-settings-write-offline-says-failed-to-fet`: while the
server is down, Add milestone shows "! Failed to fetch" under Name and marks
Name invalid. (`milestone-add-server-down-1440-light.png`)

### Accessibility

| Check | Result |
|---|---|
| Tab order on /settings/milestones: header, the section links, Name, Target date (several stops), Goal, Add milestone, then per row its sprints' Remove ("Take Board polish out of Pages beta"), Add a sprint, Add ("Add the sprint to Q1 platform"), Edit, Close, Move up, Move down; every stop named and ringed; the Move buttons described by their row's name | PASS |
| /hello: header stops then the page; the heading takes focus on open | PASS (but the skip link: P2 above) |
| Escape and focus return: milestone editor (Edit), close confirm (Close), sprint updates popover (the line, `aria-expanded=false`), model form (Sprint 11's) | PASS; the model Remove confirm: P2 above |
| Sprint updates popover: a dialog named "Updates on Board polish", the Health group with three named radios (shape and word, not colour alone), the text box "Your update" | PASS; Tab out: P2 above |
| `Accessibility.getFullAXTree`: no unnamed interactive node on /settings/milestones, with the close confirm, /settings/models with the Remove confirm, the board with the popover, /hello, /insights | PASS |
| Contrast: `scripts/contrast_check.py` (token pairs, both themes) passes; computed in the page (`s12_pages_lib.contrast`) in light and dark for Settings > Milestones, its close confirm, the model Remove confirm, the sprint strip, the popover with its delete confirm, /hello and the header: no text under 4.5 (3 for large) | PASS |

## Pages x width x theme

`PageSweepS12`: per row no sideways scroll, nothing off-screen, nothing
clipped, no overlapping toolbar items, the header one row from 1024, and no
page error, console error or failed load (Chrome's log, so a 403 or 404
shows). **102 of 102 rows PASS.**

| Page / state | 390 light | 390 dark | 1024 light | 1024 dark | 1440 light | 1440 dark |
|---|---|---|---|---|---|---|
| Board `/` | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Project | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Milestones | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Board | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Models | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Server | PASS | PASS | PASS | PASS | PASS | PASS |
| Settings > Plugins | PASS | PASS | PASS | PASS | PASS | PASS |
| Inbox | PASS | PASS | PASS | PASS | PASS | PASS |
| Triage | PASS | PASS | PASS | PASS | PASS | PASS |
| Squads | PASS | PASS | PASS | PASS | PASS | PASS |
| Squad `/squad/web` | PASS | PASS | PASS | PASS | PASS | PASS |
| Insights | PASS | PASS | PASS | PASS | PASS | PASS |
| Plugin page `/hello` | PASS | PASS | PASS | PASS | PASS | PASS |
| Requests panel (390: the Ask box) | PASS | PASS | PASS | PASS | PASS | PASS |
| Sprint updates popover | PASS | PASS | PASS | PASS | PASS | PASS |
| Milestone close confirm | PASS | PASS | PASS | PASS | PASS | PASS |
| Models Remove confirm | PASS | PASS | PASS | PASS | PASS | PASS |

(The close confirm's 409, the server's "asks first" answer, is logged by
Chrome as a failed load; allowed for that row only.)

## Bugs filed

| Slug | Priority | Task | What |
|---|---|---|---|
| `qa-bug-sprint-picker-not-grouped-by-milestone` | P0 | sprint-milestones | The Sprint pickers group by status with the milestone as a second line; the done definition says they group by milestone. `sprint-picker-1440-light.png`. `MilestonesOnTheBoard::test_header_picker_groups_by_milestone` |
| `qa-bug-phone-lane-tabs-missing-after-page` | P1 | board-leftovers-6 (and the other non-board pages) | Phone: Board after /hello, /inbox, /insights or /settings opened by URL shows no lane tabs until a reload. `phone-no-lane-tabs-390-light.png`. `PluginPages::test_phone_lane_tabs_back_after_a_page_opened_by_url` |
| `qa-bug-model-remove-confirm-no-escape` | P2 | qa-bug-models-remove-confirm-order | Escape doesn't cancel the model Remove confirm. `model-remove-escape-1440-light.png`. `ModelsRemoveConfirm::test_escape_keeps_the_model` |
| `qa-bug-settings-write-offline-says-failed-to-fet` | P2 | sprint-milestones | Server down: "Failed to fetch" as the Name field's error. `milestone-add-server-down-1440-light.png`. `SettingsWritesToken::test_write_while_the_server_is_down` |
| `qa-bug-skip-link-on-pages-without-board` | P2 | board-leftovers-6, board-insights | "Skip to In progress" on pages without the board. `skip-link-hello-1440-light.png`. `PluginPages::test_skip_link_only_where_the_board_is` |
| `qa-bug-sprint-update-popover-stays-open-after-ta` | P2 | sprint updates | Tab out leaves the popover open over the page. `update-pop-tab-out-1440-light.png`. `SprintUpdates::test_tab_out_closes_the_popover` |

(Two slugs are as `pm task add` cut them at 48 characters.) Triage: #54
(the reopened row's jump).

## Not covered, or unsure

- HOME stayed the real one for Chrome (above); temp PM_DB and PM_HOME
  everywhere.
- The plugin's keys (Y, G then Y) and the "Page not available" note were not
  driven in the browser.
- Touch emulation at tablet widths was not repeated for the Settings pages
  (board-core covered the header there).
- The sprint updates popover's Tab-out was seen in headless Chrome, where
  the browser UI is a stand-in stop; a windowed Chrome was not tried, but
  the code path (focusout without a relatedTarget) is the same there.
