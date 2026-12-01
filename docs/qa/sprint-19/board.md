# QA Sprint 19: the board in Chrome (SkillPM name, Needs you questions, squad thread and archive, roadmap move, header and phone fixes, docs)

QA task: `qa-s19-board` (parent `qa-sprint-19`). Branch `pm/qa-s19-board`;
no product file changed.

**Main tested: `73c66b0`** (merged into the branch as `fec5ed3`), on
2026-11-30, in headless Chrome over CDP with real key, mouse and touch
events (`conv-chrome-real-key-events`). Run 1 of this task wrote the module
and filed two bugs and was stopped for machine load; run 2 (this report)
merged main and re-ran everything.

Result: **Sprint 19 holds on the board, with the two bugs run 1 filed still
open.** Every task in the brief passes its done definition at 390 / 1024 /
1440 in light and dark, except:

- `squad-msg-board`: after a lead reply that arrives while the thread is
  open and is read there, the squad card still says "Messages 1 new" (the
  store's read mark is the last message) in **2 of 10 tries** this run
  (1024 light, 1440 dark; run 1: 2 of 6 plus 2 of 4 in a probe). Filed by
  run 1 as **`qa-bug-squad-card-unread-stays-after-reading`** (P1,
  Sprint 20), still open; screenshot
  [fail-squad-card-unread-1440.png](../shots/s19/fail-squad-card-unread-1440.png).
- `readme-screenshots`: the README's Roadmap image
  (`docs/design/shots/roadmap/roadmap-desk-light.png`, last changed in
  d394305) predates `roadmap-reorder-board` (3e7f406), so a planned goal
  that has not started shows no grip and no Move. Filed by run 1 as
  **`qa-bug-docs-readme-roadmap-shot-predates-move`** (P2, Sprint 20),
  still open; the board now:
  [roadmap-move-1440.png](../shots/s19/roadmap-move-1440.png).

No new bug in run 2. No P0: every done definition in the brief holds;
the two open bugs are one race in an unread count and one stale image.

`tests/qa/test_board_s19.py` (helpers `scripts/qa/s19_board_lib.py`):
**56 tests, 54 pass, 2 expected failures** (one per open bug, named after
its slug), `PM_BROWSER_TESTS=1`, one process, one Chrome. The whole module
took 756 s; in that run HeaderRule and KeyboardAndNames errored in
`setUpClass` on a CDP socket timeout (the machine was loaded; the next
classes in the same Chrome went on), and re-run alone they passed (7 tests,
242 s). Without `PM_BROWSER_TESTS` only the 7 DocsVsBoard tests run (1
expected failure), which is what `pm test` runs.

## Update 2026-12-01 (qa-s19-land-what-is-done, squad/qa merged)

Both bugs above were fixed on main on 2026-11-30; their expected-failure
marks are removed. With squad/qa (main of 2026-12-01) merged, only
`SquadThread` and `DocsVsBoard` were re-run (`--browser`, one Chrome):

- `DocsVsBoard`: 7 OK, `test_bug_readme_roadmap_shot_predates_move`
  passes (the Roadmap image was retaken after the move).
- `SquadThread`: 5 OK after one intended change:
  `test_unread_mark_on_card` looked for "Question for you" on the card's
  Messages button; since the Squads rows (6c54df3,
  changes/squads-list-rows.md) the question is the row's state ("The lead
  asks: ...") and Messages keeps only the unread count, so the test reads
  the row. `test_bug_squad_card_unread_stays_after_reading` passes: the
  unread mark cleared in every try at 390 / 1024 / 1440, light and dark.

Not re-run on the new main: Rename, NeedsYou, PluginRenderHook,
PhoneAndEllipsis, RoadmapMove, HeaderRule, KeyboardAndNames.

`qa-s19-report` re-ran the three Squads classes on squad/qa `9518c618`:
BoardVsSquads 2 OK after one intended change (the row's "Open board"
button is gone since 6c54df3; the test clicks the squad's name link),
SquadArchive 8 OK, WakeNeverSilent 2 OK. See docs/qa/sprint-19.md.

## How it was tested

- Harness: `s19_board_lib.Harness` on `s18_board_lib.Harness` (temp
  `HOME`, `PM_HOME`, `PM_DB`, `PM_SECRETS=file`, `PM_INSIGHTS_AUTO=0`, a free
  port, the real-store guard, a throwaway Chrome profile; server and Chrome
  killed at the end). Never the live board, the real store or the
  Keychain; squad wakes are mocked (`squad_reach.kick`) or run a broken
  copy of `bin/pm` in a temp repo, never `claude`.
- Worst-case seed (`seed_s19` on `seed_s18`): a long-named project with
  three-digit counts, 20+ Needs you items of every kind, squads to archive
  (`docs` with nothing open, a long-named one, `old` archived with tasks and
  a thread, `web` with work in progress), the `plan` project for the
  Roadmap (seven planned goals, Sprint 1 closed, Sprint 2 active, a goal-less
  sprint, a dependency that warns, a long goal title), the `qa-panels`
  plugin (a main panel and a header button).
- Fast timers (`lib.fast_timers`): an init script runs the board's timers
  15x faster, so about 45 s of polls on /squads take 4 s
  (`board-shows-on-another-view`).

What each class checks:

| Class | Task(s) | What |
|---|---|---|
| Rename | `rename-to-skillpm` | Tab title SkillPM and no "ServicePM" in the page on 10 views x 3 widths x 2 modes; the home link's accessible name is SkillPM everywhere; at 1440 the wordmark shows whole (not clipped by any ancestor). |
| NeedsYou | `needs-you-simple-ask` (board) | Each of 8 kinds (review with a branch: Merge it; review without one: Yes, close it; blocked: an answer in words; yours: Keep it; a structured ask; a squad escalation; the lead's question; the assistant's question on a request) answered in the strip, by keys (digit, Enter) or mouse in turn, and the state each leaves; the header count = the rows after each; Undo brings the item back; a poll while choosing keeps focus and typed text. |
| SquadThread | `squad-msg-board` | The card's unread mark and "Question for you"; the lead's question answered with a digit; writing with Ctrl+Enter; a lead reply by poll; the unread mark gone after reading (10 tries). |
| WakeNeverSilent | `squad-wake-never-silent` | "Can't be reached" with the reason in the thread for a removed folder and for a wake that dies at startup (a pm whose package fails to import). |
| BoardVsSquads | `squads-list-board-on-top`, `qa-bug-plugin-board-panel-shows-on-squads` | Exactly one of board and Squads list after header links, the command menu, Back/Forward, a squad's board from its card and back, six quick switches, right after a card drag; on /squads only `#squads-view` in main .wrap through about 45 s of polls with the plugin panel on. |
| PluginRenderHook | `qa-bug-plugin-render-hook-waits-for-next-render` | A plugin enabled after the first render: its panel and header button show within 1 s, without another render. |
| PhoneAndEllipsis | the four phone/ellipsis bugs | Sprint name on a phone never cut mid-word (2 projects x 3 themes); the update line and Triage names end at a word (4 and 2 themes); "Show requests to the PM" from the command menu on a phone opens it with focus drawn; every Filters control reachable on a phone and Simple view by a tap. |
| SquadArchive | `squad-archive-board` | Archive with nothing open (mouse, keys at 1024) and Undo; hidden by default with "N archived squads not shown"; Show archived (apart, under a head, dashed and without shadow, with Restore); Restore; the warning listing open work with Cancel / Archive anyway (Esc keeps it live); the archived squad's page with its tasks, "Archived", its thread readable and no compose box; the squad filter without archived squads unless on one; the toggle kept across a reload. |
| RoadmapMove | `roadmap-reorder-board` | The grip's arrows (focus kept, announced), Alt+Shift+Down on Move and Ctrl+Z, a mouse drag with the drop line and the toast in plain words ("Sprint 7 runs before Sprint 5") and Undo, Move to top with the dependency warning (Esc leaves the order, Move anyway applies), the board's sprint picker in the new order without a reload, the active sprint's goal fixed with its reason; on a phone the 44 px step buttons and the menu instead of a drag. |
| HeaderRule | header rule, `qa-bug-nav-later-link-stays-after-one-gives-way` | 11 views (the archived squad's page included) x 13 widths 320-1920 x mouse/touch x 2 projects: one row from 641 px, never wider than the window, every control named, the three words all or none, the last view link gives way first and the current page's never. |
| KeyboardAndNames | the new surfaces | The Needs you form, the archive confirm, the archived list, the Roadmap, the thread at 390 / 1024 / 1440: real Tab reaches every control with a visible ring, never on something hidden; Chrome's AX tree names every control, none in capitals. |
| DocsVsBoard | `readme-screenshots`, `qa-bug-docs-readme-pass2`, `qa-bug-docs-readme-agents-pass2`, `qa-bug-docs-contributing-shortcut-sections` | The strings Sprint 18 QA found are gone; CONTRIBUTING lists every board-wide shortcut section as the files spell it; no stray ServicePM; README images exist and are small, retaken after the changes they show; README_AGENTS says how to retake them. |

## Results: task x width x mode

One row per task, width and mode: checks passed of run, the checks' names,
a failing check's evidence. Every single check with its evidence is in
[board-evidence.md](board-evidence.md). Generated by
`python3 scripts/qa/s19_board_lib.py summary s19-results.json`. Width `-`
is a file check (no browser). The header sweep and the keyboard walk ran in
light only (they measure layout and focus, which the mode does not change;
the 1440 dark and 390 dark rows of the other classes cover dark).

| Task | Width | Mode | Result | Evidence |
|---|---|---|---|---|
| `header rule` | 390 | light | pass | 1/1: 11 views x mouse/touch x 2 projects (the 390 column of a 13-width sweep 320-1920) |
| `header rule` | 1024 | light | pass | 1/1: 11 views x mouse/touch x 2 projects |
| `header rule` | 1440 | light | pass | 1/1: 11 views x mouse/touch x 2 projects |
| `keyboard and names` | 390 | light | pass | 5/5: archive confirm; archived list; needs form; roadmap; thread |
| `keyboard and names` | 1024 | light | pass | 5/5: archive confirm; archived list; needs form; roadmap; thread |
| `keyboard and names` | 1440 | light | pass | 5/5: archive confirm; archived list; needs form; roadmap; thread |
| `needs-you-simple-ask` | 390 | dark | pass | 11/11: answer ask; answer blocked; answer done?; answer escalation; answer request; answer review; answer squad; answer yours; header count; undo; poll while choosing |
| `needs-you-simple-ask` | 390 | light | pass | 11/11: the 8 kinds, header count, undo, open form drawn. [needs-open-390.png](../shots/s19/needs-open-390.png) |
| `needs-you-simple-ask` | 1024 | dark | pass | 10/10: the 8 kinds, header count, undo |
| `needs-you-simple-ask` | 1024 | light | pass | 12/12: the 8 kinds, header count, undo, open form drawn, poll while choosing |
| `needs-you-simple-ask` | 1440 | dark | pass | 10/10: the 8 kinds, header count, undo |
| `needs-you-simple-ask` | 1440 | light | pass | 11/11: the 8 kinds, header count, undo, open form drawn |
| `qa-bug-docs-contributing-shortcut-sections` | - | - | pass | 1/1: section titles listed |
| `qa-bug-docs-readme-agents-pass2` | - | - | pass | 1/1: Sprint 18 strings gone |
| `qa-bug-docs-readme-pass2` | - | - | pass | 1/1: Sprint 18 strings gone |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | 390 | dark | pass | 2/2: Triage task name, default; Triage task name, sightline |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | 390 | light | pass | 2/2: Triage task name, default; Triage task name, sightline |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | 1024 | dark | pass | 4/4: update line, default; foolscap; gloaming; gruvbox |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | 1024 | light | pass | 4/4: update line, default; foolscap; gloaming; gruvbox |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | 1440 | dark | pass | 4/4: update line, default; foolscap; gloaming; gruvbox |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | 1440 | light | pass | 4/4: update line, default; foolscap; gloaming; gruvbox |
| `qa-bug-nav-later-link-stays-after-one-gives-way` | 320-1920 | light | pass | 1/1: order of giving way, 13 widths x 11 views x mouse/touch x 2 projects |
| `qa-bug-phone-filters-taller-than-screen` | 390 | dark | pass | 1/1: every Filters control on screen, Simple view by a tap |
| `qa-bug-phone-filters-taller-than-screen` | 390 | light | pass | 1/1: every Filters control on screen, Simple view by a tap |
| `qa-bug-phone-show-requests-command-does-nothing` | 390 | dark | pass | 1/1: Show requests to the PM |
| `qa-bug-phone-show-requests-command-does-nothing` | 390 | light | pass | 1/1: Show requests to the PM |
| `qa-bug-phone-sprint-name-cut-mid-word` | 390 | dark | pass | 6/6: demo and long project x default, foolscap, sightline |
| `qa-bug-phone-sprint-name-cut-mid-word` | 390 | light | pass | 6/6: demo and long project x default, foolscap, sightline |
| `qa-bug-plugin-board-panel-shows-on-squads` | 1440 | light | pass | 1/1: only the Squads list in main .wrap (~45 s of polls) |
| `qa-bug-plugin-render-hook-waits-for-next-render` | 1024 | dark | pass | 1/1: panel and button 1 s after the plugin mounts |
| `qa-bug-plugin-render-hook-waits-for-next-render` | 1440 | light | pass | 1/1: panel and button 1 s after the plugin mounts |
| `readme-screenshots` | - | - | **fail** | 3/4: README_AGENTS.md says how to retake them; both README images exist and are small; retaken after roadmap-reorder-board. **Failing:** retaken after roadmap-reorder-board: docs/design/shots/roadmap/roadmap-desk-light.png last changed in d394305; 3e7f406 is not before it (`qa-bug-docs-readme-roadmap-shot-predates-move`) |
| `rename-to-skillpm` | 390 | dark | pass | 20/20: title and home link name on 10 views |
| `rename-to-skillpm` | 390 | light | pass | 20/20: title and home link name on 10 views |
| `rename-to-skillpm` | 1024 | dark | pass | 20/20: title and home link name on 10 views |
| `rename-to-skillpm` | 1024 | light | pass | 20/20: title and home link name on 10 views |
| `rename-to-skillpm` | 1440 | dark | pass | 30/30: title, home link name and the whole wordmark on 10 views |
| `rename-to-skillpm` | 1440 | light | pass | 30/30: title, home link name and the whole wordmark on 10 views |
| `rename-to-skillpm` | - | - | pass | 1/1: no stray ServicePM in the READMEs |
| `roadmap-reorder-board` | 390 | dark | pass | 3/3: drawn; fixed; phone |
| `roadmap-reorder-board` | 390 | light | pass | 3/3: drawn; fixed; phone |
| `roadmap-reorder-board` | 1024 | dark | pass | 7/7: altshift; drag; drawn; fixed; keys; picker; warning |
| `roadmap-reorder-board` | 1024 | light | pass | 7/7: altshift; drag; drawn; fixed; keys; picker; warning |
| `roadmap-reorder-board` | 1440 | dark | pass | 7/7: altshift; drag; drawn; fixed; keys; picker; warning |
| `roadmap-reorder-board` | 1440 | light | pass | 7/7: altshift; drag; drawn; fixed; keys; picker; warning. [move-warning-1440.png](../shots/s19/move-warning-1440.png), [roadmap-move-1440.png](../shots/s19/roadmap-move-1440.png) |
| `squad-archive-board` | 390 | dark | pass | 7/7: filter; hidden; history; restore; toggle; undo; warning |
| `squad-archive-board` | 390 | light | pass | 7/7: filter; hidden; history; restore; toggle; undo; warning. [archived-shown-390.png](../shots/s19/archived-shown-390.png) |
| `squad-archive-board` | 1024 | dark | pass | 7/7: filter; hidden; history; restore; toggle; undo; warning |
| `squad-archive-board` | 1024 | light | pass | 7/7: filter; hidden; history; restore; toggle; undo (by keys); warning |
| `squad-archive-board` | 1440 | dark | pass | 7/7: filter; hidden; history; restore; toggle; undo; warning |
| `squad-archive-board` | 1440 | light | pass | 8/8: the 7, and Show archived kept across a reload |
| `squad-msg-board` | 390 | dark | pass | 5/5: answer the lead's question in the thread; lead reply arrives by poll; unread mark gone after reading; unread mark on the card; write with Ctrl+Enter |
| `squad-msg-board` | 390 | light | pass | 5/5: the same |
| `squad-msg-board` | 1024 | dark | pass | 5/5: the same |
| `squad-msg-board` | 1024 | light | **fail** | 4/5. **Failing:** unread mark gone after reading: 'Messages 1 new' after 5.1 s; your read mark 33 of 33 (`qa-bug-squad-card-unread-stays-after-reading`) |
| `squad-msg-board` | 1440 | dark | **fail** | 4/5. **Failing:** unread mark gone after reading: 'Messages 1 new' after 5.1 s; your read mark 48 of 48 (`qa-bug-squad-card-unread-stays-after-reading`). [fail-squad-card-unread-1440.png](../shots/s19/fail-squad-card-unread-1440.png) (run 1, 1440 light) |
| `squad-msg-board` | 1440 | light | pass | 9/9: the 5, and 4 more tries of the unread mark (all cleared this time) |
| `squad-wake-never-silent` | 390 | dark | pass | 1/1: Can't be reached: removed folder ("... is gone") |
| `squad-wake-never-silent` | 1024 | light | pass | 1/1: Can't be reached: wake dies at startup ("stopped before it reported") |
| `squad-wake-never-silent` | 1440 | light | pass | 1/1: Can't be reached: removed folder. [wake-removed-folder-1440.png](../shots/s19/wake-removed-folder-1440.png) |
| `squads-list-board-on-top` | 390 | light | pass | 9/9: one view after the Squads and Board links, both commands, Back, Forward, a squad's board from its card and Back, six quick switches |
| `squads-list-board-on-top` | 1024 | dark | pass | 10/10: the 9, and right after a card drag |
| `squads-list-board-on-top` | 1440 | light | pass | 11/11: the 10, and the board never drawn on /squads (~45 s of polls) |

## Bugs

Both found and filed in run 1 (Sprint 20, labels qa and bug); both still
open on `73c66b0`, each an expectedFailure named after its slug:

| Bug | Priority | Test |
|---|---|---|
| `qa-bug-squad-card-unread-stays-after-reading` | P1 | `SquadThread.test_bug_squad_card_unread_stays_after_reading` |
| `qa-bug-docs-readme-roadmap-shot-predates-move` | P2 | `DocsVsBoard.test_bug_readme_roadmap_shot_predates_move` |

Run 2 found nothing new.

## Knowledge base

- `board-shows-on-another-view` attempt 1: confirmed worked by run 1
  (BoardVsSquads, on 9716bdb); held again on 73c66b0 (no new entry).
- `header-overflow-untested-widths` attempt 11 (nav-room.js: the current
  page's link always shows, the rest give way last-first): confirmed worked
  by `qa-s19-board` run 2 (HeaderRule).
- `conv-chrome-real-key-events` attempt 1 (a command-menu command runs
  after the click that chose it): confirmed worked by run 2
  (`PhoneAndEllipsis.test_requests_command_on_a_phone`).
- None of the other tasks in the brief has a kb entry with a claimed
  outcome (`pm kb list --task <slug>` is empty for each).

## Not covered, or unsure

- Not every check runs at every width and mode, to keep Chrome time down
  on a loaded machine: `squad-wake-never-silent` at 3 combinations,
  `squads-list-board-on-top` at 3, the plugin render hook at 2,
  `qa-bug-plugin-board-panel-shows-on-squads` at 1440 light only, the phone
  bugs at 390 only (by definition), the header sweep and keyboard walk in
  light only.
- `roadmap-reorder-board` says every place that lists sprints follows a move
  without a reload: the board's sprint picker is checked; the sprint
  strip's "next" and Settings are not.
- The unread-count bug is a race: 2 of 10 tries this run, so one passing
  run would not show it fixed. The test makes 10 tries for that reason.
- The phone header shows on two rows when the test plugin's "QA extra"
  header button is on (`needs-open-390.png`). The header rule allows two
  rows at 640 px and under, and that button is the test plugin's own
  insertion into the bar, not a supported plugin API, so it is not filed.
- Under load, a CDP call can time out (the first whole-module run lost
  HeaderRule and KeyboardAndNames to it); re-run those classes alone.

## Reproduce

    python3 scripts/qa/s19_board_lib.py tests --shots /tmp/pm-qa-s19
    python3 scripts/qa/s19_board_lib.py summary /tmp/pm-qa-s19/s19-results.json
