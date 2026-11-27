# QA report: Sprint 13

**Sprint 13: "QA of Sprint 12, then the next increment"**: 36 tasks
delivered (`pm sprint show "Sprint 13" --json`, `counts.done` = 36,
`retro.done`; closed 2026-11-27, "Sprint closed: 36 done.").

QA parent task `qa-sprint-13`, in four parts. The detailed per-part reports
are kept as written:

| Part | Task | Report | Main tested | Tests |
| --- | --- | --- | --- | --- |
| Security re-test, new assignment and URL rules, adversarial | `qa-s13-security` | [sprint-13/security.md](sprint-13/security.md) | `3040580` | `tests/qa/test_security_s12.py` (313, 59 markers removed), `tests/qa/test_security_s13.py` (404, new); `scripts/qa/s13_security_lib.py`, `s13_security_strict.py` |
| CLI re-test, `pm request list` and close, duplicate counts | `qa-s13-cli` | [sprint-13/cli.md](sprint-13/cli.md) | `3040580` | `tests/qa/test_cli_sprint13.py` (15, new), `test_cli_sprint12.py` (41, 4 markers removed), `test_cli_sprint11.py` (35, 2 tests updated), `test_cli_sprint9/10.py` |
| Board in Chrome, phone board after every page, grouped pickers | `qa-s13-board` | [sprint-13/board.md](sprint-13/board.md) | `3040580` | `tests/qa/test_board_s13.py` (19, new), `test_board_s12.py` (32) and `test_board_pages_s12.py` (29): 8 markers removed, one test rewritten; every earlier board module; `scripts/qa/s13_board_lib.py`, `run_modules.py` fix |
| This report | `qa-s13-report` | this file | `24d7bd5` (current main) | the seven Sprint 11-13 modules the parts touched, plus `test_board_s12.py`, re-run on current main + squad/qa (see "Re-test on current main") |

**Main tested**: `3040580` (Merge pm/board-fixes-s12) in every part.
**Current main: `24d7bd5`** (Merge pm/request-planner-mode). Main moved
after the parts ran: it merged leftovers-s13 (`92ddf3f`), antigravity-support
(`1826ef5`, then `b6a8fad`) and request-planner-mode (`24d7bd5`), touching
`pmtool/text_mask.py`, `request_cli.py`, `assistant.py`, `inbox_feed.py`,
`transcripts.py`, `static/combobox.js`, `search-row-fit.js`, `feed-rows.js`
and more (71 files). Those are Sprint 14 tasks and not judged here; this
report re-ran the modules the parts touched on them, to see whether they
regress what was re-tested. The report branch `pm/qa-s13-report` is
`squad/qa` (`a06fdab`, all three parts merged) with main `24d7bd5` merged
in.

**scripts/check.sh (`pm test`)**:

- qa-s13-security worktree (`3040580` + its files): PASS (compile,
  changelog, logo, tests, smoke).
- qa-s13-cli worktree: PASS, 181.7 s (test_cli_sprint13 running alongside).
- qa-s13-board worktree: PASS (merge check into squad/qa: 146.9 s).
- This branch (`24d7bd5` + squad/qa + this report): PASS, 191.4 s.

**Full tests/qa results per module** (each module in full, alone,
`python3 scripts/qa/run_modules.py OUTDIR MODULE`, i.e. `python3 -m
unittest discover -s <worktree>/tests/qa -t <worktree> -p MODULE`):

| Module | Part | On `3040580` (the part's final run) | On `24d7bd5` + squad/qa (this report) |
| --- | --- | --- | --- |
| `test_security_s12.py` | security | 313 ran, 274 pass, 39 skipped (limits), 0 expected failures (59 markers removed), OK | 313 ran, 39 skipped, 0 expected failures, OK, 36 s: unchanged |
| `test_security_s13.py` (new) | security | 404 ran, 249 pass, 101 expected failures (7 bugs), 54 skipped (limits), OK | 404 ran, 101 expected failures, 54 skipped, 0 unexpected successes, OK, 163 s: unchanged |
| `test_cli_sprint9.py` | cli | 61 OK, 136 s | not re-run (untouched by this QA) |
| `test_cli_sprint10.py` | cli | 46 OK, 289 s | not re-run (untouched by this QA) |
| `test_cli_sprint11.py` | cli | first run 2 errors (the close note left `pm_replies` by design, d6199b6); after the update 35 OK, 82 s | 35 OK, 276 s: unchanged |
| `test_cli_sprint12.py` | cli | 41 OK, no expected failure left (4 markers removed), 107 s | 41 OK, 202 s: unchanged |
| `test_cli_sprint13.py` (new) | cli | 15 OK (1 expected failure: the bug filed), 104 s alone | 15 OK (1 expected failure, 0 unexpected successes), 109 s: unchanged |
| `test_board_core.py` | board | 29 OK, 141 s | not re-run |
| `test_board_s10.py` | board | 37 OK, 283 s | not re-run |
| `test_board_s11.py` | board | 27 OK, 470 s | not re-run |
| `test_board_pages.py` | board | 57 OK, 245 s | not re-run |
| `test_board_pages_s10.py` | board | 31 OK, 210 s | not re-run |
| `test_board_pages_s11.py` | board | 32 OK, 525 s | not re-run |
| `test_board_pages_s12.py` | board | 29 OK, no marker left (6 `known_bug` removed, one test rewritten), 430 s | 29 OK, no marker, 395 s: unchanged |
| `test_board_s12.py` | board | 32 OK, no expected failure left (2 removed), 1936 s | 32 OK, no expected failure, 1724 s: unchanged |
| `test_board_s13.py` (new) | board | 19 OK (3 expected failures: the 3 bugs filed), 306 s | 19 OK (3 expected failures, 0 unexpected successes), 351 s: unchanged |

### Re-test on current main

On `24d7bd5` + squad/qa (this branch, `git merge main` brought in 71
files), the eight modules above ran one after another, three groups
side by side (security, CLI, board): **all OK, the same counts as on
`3040580`**: no failure, no error, **no unexpected success** (so none of
the 11 bugs filed this sprint was fixed by the later merges, and no marker
was removed), no new failure (so no regression of what this QA re-tested,
and no test needed updating for an intended change). None of the 11 bugs
is `done` (`pm task list --label qa --json`: all `backlog`), so no other
targeted re-test was due. No new bug was filed.

## Result

Per delivered task, combining the parts (a task tested in several parts
fails if any part fails it; a parent fails while a sub-task fails):
**34 pass** (27 product tasks, 7 QA tasks as "QA itself"), **2 fail**, 0
other, out of 36, on `3040580`; the re-run on `24d7bd5` changes none of
them (see "Re-test on current main").

Sprint 12 bugs: **all 19 fixed** and re-tested by their own steps on
`3040580`: pass (7 security by S, 4 CLI by C, 8 board by B). The three
triage-born tasks (#52 reopened-duplicate-in-milestone-progress, #53
flaky-mask-perf-test, #54 reopened-milestone-row-jumps) and
leftovers-board-leftovers-6 (#51): pass. No `expectedFailure` or
`known_bug` is left in the Sprint 12 modules.

Bugs filed this sprint: **11**, all `qa` + `bug` (7 also `security`): 0 P0,
4 P1, 7 P2. All are still `backlog` (sub-tasks of mask-gaps-s13 and
board-fixes-s13, Sprint 14). This report filed no new bug.

## Delivered tasks

Source: S = security.md, C = cli.md, B = board.md (all on `3040580`);
QA12 = docs/qa/sprint-12.md (board-leftovers-6 was merged as `2f4b40a`, the
main Sprint 12 QA tested).

| # | Task | Source | Result | Bug / notes |
| --- | --- | --- | --- | --- |
| 1 | qa-bug-sprint-picker-not-grouped-by-milestone | B | pass (fixed, 39e2cc1) | Header, task sheet and New task pickers grouped under milestone headings in `pm sprint list`'s order, "No milestone" last, no second "Milestone:" line (the PM's decision, see below); at scale (6 milestones, 40 sprints) headings, membership, typing, keyboard, 390/1024/1440 x both themes, AX tree pass. Next to it: **the list can't be scrolled** (`qa-bug-sprint-picker-list-wont-scroll`, P1; combobox.js since 2597623, older than the grouping, so not P0) and the "No milestone" group's name is upper case (`qa-bug-no-milestone-group-name-uppercase`, P2). |
| 2 | board-fixes-s12 | B, C | pass | Parent of rows 1, 11, 26-31, 33, 34: all pass. |
| 3 | qa-sprint-12 | S, C, B | QA itself (Sprint 12 QA) | Parent of rows 4-9; result in docs/qa/sprint-12.md (40 pass / 3 fail of 43). |
| 4 | qa-s12-token-helpers | B, C, S | QA itself | The earlier modules it fixed for the write token: all OK on `3040580` (B ran the 6 earlier board modules, C cli9/10/11). |
| 5 | qa-s12-security | S | QA itself | `test_security_s12.py`: its 59 expected failures pass as plain tests (strict run), markers removed, 313 ran OK. |
| 6 | qa-s12-cli | C | QA itself | `test_cli_sprint12.py`: 4 markers removed, 41 OK. |
| 7 | qa-s12-board-core | B | QA itself | `test_board_s12.py`: 2 markers removed, 32 OK. |
| 8 | qa-s12-board-pages | B | QA itself | `test_board_pages_s12.py`: 6 `known_bug` removed, the picker test rewritten, 29 OK. |
| 9 | qa-s12-report | S, C, B | QA itself | docs/qa/sprint-12.md; its 19 bugs and 3 triage items re-tested (see "Sprint 12 bugs re-tested"). |
| 10 | qa-bug-password-forms-not-masked | S | pass (fixed, a699f72) | 13 forms through `pm task add --detail`, `pm task update --notes`, `pm comment add -`; keep guard (`PM_DB=/tmp/x`, prose, `${VAR}`) kept. Other forms filed: `qa-bug-escaped-json-password-kept` (P1), `qa-bug-quoted-password-cut-at-punctuation`, `qa-bug-password-name-suffix-and-flag-forms` (P2). |
| 11 | qa-bug-phone-lane-tabs-missing-after-page | B | pass (fixed, 2157705, 338fe85) | /hello, /inbox, /insights, /settings by URL then Board; and 11 pages by URL and by link, Back, Forward, dark, 768 touch (`PhoneAfterEveryPage`). |
| 12 | mask-gaps-s12 | S | pass | Parent of rows 10, 16-21, 32: all pass. |
| 13 | leftovers-from-board-leftovers-5 | C, B, QA12 | **fail** | Items (2) milestone move, (4) `pm serve --status` on a hung server, (5) `durShort` in days: C pass. (3) folded links' Tab order and (6) the search row's lines: pass in QA12 (board-core, `2f4b40a`). (1) plugin API (`board.page`, `board.navLink` "through the header's width rules"): pages pass (QA12, B), but **at 390 px in a project without Triage items the Hello link makes the header 25 px wider than the screen** (Activity cut, live dot off screen, the page pans sideways): `qa-bug-phone-header-overflows-with-plugin-link` (P1). Counted as a fail by this report's reading (see caveats). |
| 14 | activity-feed-pm-request-close-on-a-waiting-requ | C | pass | One feed row "Request 1 closed as planned" for a close on a waiting request, not two (`RetestFixedBugs.test_close_on_a_waiting_request_one_row`, `RequestClose`). |
| 15 | board-leftovers-6 | C, B, S, QA12 | **fail** | Parent of rows 13, 14; fails while row 13 fails. The five bugs QA12 found next to it are fixed (rows 11, 22-24, 30). |
| 16 | qa-bug-invisible-marks-split-key | S | pass (fixed, a699f72) | s12 cases and the CLI (U+034F every 6th char, U+FE0F/U+3164/U+0301/U+FE00/U+FFA0, branch and sprint name refused); harder marks pass. Control characters filed: `qa-bug-control-chars-split-key` (P2). |
| 17 | qa-bug-url-password-with-slash-or-at | S | pass (fixed) | `/`, `@`, both, `:`, `%40`, `%`-encoded. `#`, `?`, `]`, empty user, `@` in the user, IPv6 host filed: `qa-bug-url-password-hash-empty-user-ipv6` (P1). |
| 18 | qa-bug-provider-formats-whsec-gldt | S | pass (fixed) | `whsec_`, `gldt-`, `glrt-` (CLI), routable `glrt-t1_`, `glcbt-`, `glsoat-`. `whsec_` + base64 (Svix) filed: `qa-bug-whsec-base64-secret-partly-kept` (P2). |
| 19 | qa-bug-overmask-values-after-secret-names | S | pass (fixed) | Timestamps, SHAs, UUIDs after a secret name stored as written; 78 ordinary texts and 680 paragraphs of repo text unchanged. |
| 20 | qa-bug-project-rename-skips-secret-check | S | pass (fixed) | `--db-only --force`, `--force`, `--dry-run`: refused, not echoed, nothing renamed; `ghp_`/`sk-proj-` lowercased, `team-<id>`, `team.<id>`. Joined by `_` or a letter filed: `qa-bug-aws-id-joined-in-identifier` (P2). |
| 21 | qa-bug-squad-lead-session-unchecked | S | pass (fixed) | A key refused and not echoed, a UUID accepted; variants refused; `requests.session_id` same check. |
| 22 | qa-bug-request-list-stops-at-50 | C | pass (fixed, 53e8080) | 52 requests: `--json` 52 and `more: 0`, the text 52 rows; `/api/requests` 50 + `older.count` 2. Regression matrix 0/1/50/51/120 and `--limit`: pass. |
| 23 | qa-bug-request-close-no-feed-row | C | pass (fixed) | Close in the status it has: exactly one row "Request 1 closed as planned" (`via: close`). |
| 24 | qa-bug-inbox-close-says-pm-replied | C | pass (fixed) | Inbox item and events: no "The PM replied", `pm_heard` null, `pm_replies` `[]`, the note in the thread as kind `close`. test_cli_sprint11's 2 tests updated for this intended change (d6199b6). |
| 25 | qa-bug-readme-milestones-reorder | C | pass (fixed) | README names Move up / Move down, the move route and `pm milestone move`. |
| 26 | qa-bug-search-row-wraps-with-long-label | B | pass (fixed, 0836344) | 840/904/936 mouse, 900/960/1016 touch one line, 641 touch two lines, both themes, 29-character label. |
| 27 | qa-bug-insights-one-plural-wording | B | pass (fixed, d82fa51) | "1 duplicate left out", "1 QA bug, 1 fixed". |
| 28 | qa-bug-model-remove-confirm-no-escape | B | pass (fixed, 91ab0ad) | Escape closes the row, focus on Remove, model kept. |
| 29 | qa-bug-settings-write-offline-says-failed-to-fet | B | pass (fixed, 66f7907) | "Couldn't reach the board server. Your change wasn't saved; ..." (role=alert above the buttons), typed text kept. |
| 30 | qa-bug-skip-link-on-pages-without-board | B | pass (fixed, 88f45eb) | /hello, /insights, /settings/milestones, /inbox, /triage: no usable skip link. |
| 31 | qa-bug-sprint-update-popover-stays-open-after-ta | B | pass (fixed, 50764c8) | Tab x3 from Post update: popover closed. |
| 32 | flaky-mask-perf-test | S | pass | tests/test_mask_gaps.py (with `Performance.test_large_single_tokens`) passed twice under load. |
| 33 | leftovers-board-leftovers-6 | B | pass | Item (1): the Triage icon clear of its badge at 390 with 7/99/120 items, both themes, 44x44. Item (2) a note, nothing to test. |
| 34 | reopened-milestone-row-jumps | B | pass | A reopened milestone moves once, straight to `pm milestone list`'s order (sampled every 50 ms for 2 s). |
| 35 | cli-fixes-s12 | C | pass | Parent of rows 22-25, 36: all pass. |
| 36 | reopened-duplicate-in-milestone-progress | C, B | pass (fixed, 53e8080) | Milestone line, strip, `pm stats`, `pm sprint show/list`, Insights, burn-up agree through open, done, reopened and moved duplicates (C's matrix; B on the page). Next to it: `pm status` counts done duplicates as done under its own milestone line (`qa-bug-status-counts-done-duplicates`, P2; README's rule doesn't name `pm status`); triage #58 (burn-up of a closed sprint vs its retro, an observation). |

Tally: **34 pass** (27 product tasks, 7 QA tasks as "QA itself"), **2
fail** (rows 13, 15). Every fail row names a bug that exists and is
labelled `qa` + `bug` (`qa-bug-phone-header-overflows-with-plugin-link`).

### Tasks no part covered

None: every delivered task has at least one part (Source column). Items
(3) and (6) of row 13 were not re-run by this sprint's parts; they rest on
QA12's checks on `2f4b40a` (board-leftovers-6 itself has not changed
since), and on test_board_s12's `TabletLeftovers`, which B and this report
re-ran. The seven QA tasks (rows 3-9) are QA itself; parents (rows 2, 12,
15, 35) are judged by their children's rows.

## Sprint 12 bugs re-tested

All 19 bugs docs/qa/sprint-12.md filed, plus the tasks born from its triage
items, by their own steps on `3040580`:

| Bug (Sprint 12) | P | Fixed in | Part | Result |
| --- | --- | --- | --- | --- |
| qa-bug-sprint-picker-not-grouped-by-milestone | P0 | board-fixes-s12 (39e2cc1) | B | pass |
| qa-bug-password-forms-not-masked | P1 | mask-gaps-s12 (a699f72) | S | pass |
| qa-bug-phone-lane-tabs-missing-after-page | P1 | board-fixes-s12 (2157705, 338fe85) | B | pass |
| qa-bug-invisible-marks-split-key | P2 | mask-gaps-s12 | S | pass |
| qa-bug-url-password-with-slash-or-at | P2 | mask-gaps-s12 | S | pass |
| qa-bug-provider-formats-whsec-gldt | P2 | mask-gaps-s12 | S | pass |
| qa-bug-overmask-values-after-secret-names | P2 | mask-gaps-s12 | S | pass |
| qa-bug-project-rename-skips-secret-check | P2 | mask-gaps-s12 | S | pass |
| qa-bug-squad-lead-session-unchecked | P2 | mask-gaps-s12 | S | pass |
| qa-bug-request-list-stops-at-50 | P2 | cli-fixes-s12 (53e8080) | C | pass |
| qa-bug-request-close-no-feed-row | P2 | cli-fixes-s12 | C | pass |
| qa-bug-inbox-close-says-pm-replied | P2 | cli-fixes-s12 (d6199b6) | C | pass |
| qa-bug-readme-milestones-reorder | P2 | cli-fixes-s12 | C | pass |
| qa-bug-search-row-wraps-with-long-label | P2 | board-fixes-s12 (0836344) | B | pass |
| qa-bug-insights-one-plural-wording | P2 | board-fixes-s12 (d82fa51) | B | pass |
| qa-bug-model-remove-confirm-no-escape | P2 | board-fixes-s12 (91ab0ad) | B | pass |
| qa-bug-settings-write-offline-says-failed-to-fet | P2 | board-fixes-s12 (66f7907) | B | pass |
| qa-bug-skip-link-on-pages-without-board | P2 | board-fixes-s12 (88f45eb) | B | pass |
| qa-bug-sprint-update-popover-stays-open-after-ta | P2 | board-fixes-s12 (50764c8) | B | pass |
| reopened-duplicate-in-milestone-progress (triage #52) | P2 | cli-fixes-s12 | C, B | pass |
| flaky-mask-perf-test (triage #53) | - | mask-gaps-s12 | S | pass |
| reopened-milestone-row-jumps (triage #54) | - | board-fixes-s12 | B | pass |
| leftovers-board-leftovers-6 (triage #51) | - | board-fixes-s12 | B | pass |

Each had an expected failure in its part's Sprint 12 module; all were
unexpected successes on `3040580` and the markers are gone (S 59, C 4, B
8). Their comments name the fix.

## Regressions the PM asked for

| Regression | Part | Test | Result |
| --- | --- | --- | --- |
| Over-masking of ordinary agent text (after the wider assignment and URL rules) | S | `test_security_s13.py` keep cases, `RepoSamples`, `OverMaskCli` | **pass**: 78 ordinary texts (SHAs, UUIDs, ISO and epoch times, `token_expires_at:`, prose, code, CLI help, URLs without credentials, paths, `PM_DB=/tmp/x`, Markdown) and 680 paragraphs of docs/qa plus every changes/*.md, in process and through `pm task add --detail`: none changed. The transcript masker still over-masks a few, as documented. |
| The phone board after every page | B | `test_board_s13.py::PhoneAfterEveryPage` | **pass**: 11 pages by URL and by link at 390, Board, Back, Forward; dark; 768 touch. Found next to it: `qa-bug-phone-header-overflows-with-plugin-link` (P1, `PhoneHeaderFits`). |
| The grouped pickers with many sprints and milestones | B | `test_board_s13.py::GroupedPickers` | **pass except scrolling**: 6 milestones, 40 sprints, closed and open, no-milestone sprints, long names; headings = `pm sprint list`; Show closed; typing; keyboard; 390/1024/1440 x both; AX tree. Fails: the list won't scroll (`qa-bug-sprint-picker-list-wont-scroll`, P1), "No milestone" group name upper case (P2). In a group rows are active, planned, closed (the select's documented order), not `pm sprint list`'s position order: recorded as designed. |
| `pm request list` and close | C | `test_cli_sprint13.py::RequestList`, `RequestClose` | **pass**: 0, 1, 50, 51, 120 requests, `--limit`, `--status`, `--waiting`, errors; close on waiting / acked / already-in-status / twice / reply-then-close / several tasks / bad ids: one feed row per close, "The PM replied" only after a real reply. A second close of a closed request gives a second identical row: by cli-fixes-s12's "one row per close", not filed. |
| Duplicate counts across every counter | C, B | `test_cli_sprint13.py::DuplicateCounts`, `test_board_s13.py::DuplicateCounts` | **pass except `pm status`**: `pm sprint show/list`, `pm stats`, `/api/insights`, milestone show/list and the sprint row, `countTasks()`, the burn-up, the retro, the strip and Insights on the page agree through a done, reopened, moved and carried duplicate (differences only by documented rules: the strip adds carried tasks, the retro and a closed sprint's burn-up are as of the close). `pm status` counts done duplicates as done: `qa-bug-status-counts-done-duplicates` (P2). Triage #58: a closed sprint's burn-up counts a duplicate reopened after the close as completed at it. |

## The PM's picker decision

The Sprint 12 P0 (`qa-bug-sprint-picker-not-grouped-by-milestone`) asked
whether the pickers' "Milestone: X" second line was the design. **The PM
decided: the Sprint pickers group sprints under milestone headings and no
longer show a second "Milestone: X" line** (qa-s13-board's brief; fixed in
board-fixes-s12, 39e2cc1).

How the test checks it now: `test_board_pages_s12.py::MilestonesOnTheBoard.test_pickers_show_each_sprints_milestone`
was renamed **`test_pickers_group_sprints_under_their_milestone`** and
rewritten. With "Later" taken out of Q1 platform (a sprint in no
milestone), the header picker, the task sheet's and New task's Sprint
fields each show the headings in `pm sprint list`'s milestone order, then
"No milestone"; every sprint sits under its own milestone's heading; each
group is named "Milestone X" (or "No milestone"); each row has one
Active/Planned/Closed marker and no second "Milestone:" line; "All
sprints" / "No sprint" stay outside the groups; typing "Q1 plat" keeps
only Platform 1 and 2 under the "Q1 platform" heading.
`test_header_picker_groups_by_milestone` (the old `known_bug`) passes;
`test_board_s13.py::GroupedPickers` checks the same at scale. Main now also
groups the bulk bar's Sprint menu by milestone (69d3045, leftovers-s13,
Sprint 14; not tested here).

## Security

From security.md (on `3040580`).

**What was attacked** (`test_security_s13.py`, 223 masking cases: 145
attacks, 78 ordinary texts, through `text_mask.mask_text` and
`transcript_mask.mask`, then one case per bug through an agent's `pm`: DB
rows, raw DB file, `pm task show` / `pm comment list`, as stored and as a
reader sees it):

- the assignment rule: quoting (triple quotes, `r""`, `b''`, `$'...'`,
  `@"..."`, escaped and double-escaped JSON, AWS `SecretString`, smart
  quotes, TOML inline tables, Go, JS template literals, tabs), values
  (punctuation, spaces, paths, dots, example words, 11 characters, diceware),
  names (suffixes, camelCase, dotted, `MYSQL_PWD`, `PGPASSWORD`,
  `JWT_SECRET`, `X-Auth-Token:`, full-width, zero-width, NBSP, CR/LF) and CLI
  forms (`docker -e`, `--build-arg`, `kubectl --from-literal`, `keytool`,
  `psql`, `openssl -passin`, `curl -u`, `sshpass`, `gh secret set`,
  heredocs, PowerShell, `.netrc`);
- the URL rule: `/ @ : # ? ]` and `%`-encoded passwords, empty users,
  e-mail users, IPv6, multi-host MongoDB, many schemes, JDBC forms, quotes;
- invisible characters inside a key (controls, C1, U+2028, joiners, tags,
  selectors, fillers, combining and enclosing marks);
- provider formats (`whsec_` + base64, `gldt-`, routable `glrt-`/`glpat-`,
  `glcbt-`, `glsoat-`);
- identifiers (`check_identifier`, `check_session_id` through `pm project
  rename`, `--lead-session`, slugs, labels), with ordinary names accepted.

**Sprint 12 security bugs**: all 7 pass (rows 10, 16-21), and
`flaky-mask-perf-test` (row 32).

**Over-masking**: none found in task text (see "Regressions").

**Bugs filed** (none breaks a delivered done definition, so none P0):

| Bug | P | What gets past |
| --- | --- | --- |
| `qa-bug-escaped-json-password-kept` | P1 | `{\"password\":\"v\"}` (JSON in a string: log lines, SecretString, kubectl's last-applied-configuration) kept in full |
| `qa-bug-url-password-hash-empty-user-ipv6` | P1 | URL passwords with `#`/`?`/`]`, an empty user (`redis://:pw@`), an `@` in the user, or an IPv6 host; both maskers |
| `qa-bug-quoted-password-cut-at-punctuation` | P2 | a quoted value stops at `& ; , \| ( < [ {`, a space or the other quote; triple quotes, `r""`, `b''`, `$'...'`, `@"..."`, `("...")` not read |
| `qa-bug-password-name-suffix-and-flag-forms` | P2 | `PASSWORD2=`, `db_password1=`, `passwordValue=`, `api.key=`, `keytool -storepass`, `psql -password`, `curl -u user:pass`, `.netrc`, tab separator |
| `qa-bug-control-chars-split-key` | P2 | DEL, BEL, ESC, NUL or a C1 control inside a key |
| `qa-bug-whsec-base64-secret-partly-kept` | P2 | `whsec_` + base64 masked only up to the first `+` or `/` |
| `qa-bug-aws-id-joined-in-identifier` | P2 | a lowercased AWS id after `_` or a letter, or before a digit, in identifiers |

101 expected failures in `test_security_s13.py`, one per (case, path) of
these bugs; `scripts/qa/s13_security_strict.py` (`QA_S13_STRICT=1`) runs
them as plain tests and the failures are exactly those 101. 54 skipped
tests are documented limits, not bugs (security.md "Not bugs").

**Not attacked**: the board token and API (attacked in Sprint 12; mask-gaps-s12
did not change them); `requests.session_id` in process only; NUL in process
only (an argument can't hold it); the transcript masker's known
over-masking was not re-measured. Main's later change to
`pmtool/text_mask.py` (leftovers-s13 / antigravity / planner, Sprint 14)
was covered only by this report's re-run of the two security modules.

## Checklist sections (docs/qa/checklist.md)

| Section | Result | Notes |
| --- | --- | --- |
| 1. Delivered tasks | fail (2 of 36) | All 36 have a row above, checked on `3040580` (main, after every Sprint 13 merge) and the touched modules re-run on `24d7bd5`; every fail names a `qa` + `bug` task. |
| 2. Tests | pass | `pm test` PASS in the security, CLI and board worktrees and on this branch (`24d7bd5` + squad/qa). |
| 3. Use the product | fail (bugs filed) | Browser (B): the 10 board fixes by their steps, phone board after 11 pages, pickers at scale, duplicate counts on the page, 390/1024/1440 x both themes, AX tree and contrast. Fails: picker scroll (P1), phone header with a plugin link (P1), "No milestone" group name (P2). CLI (C): every Sprint 13 CLI fix, `pm request list/close` matrix, duplicate counts in every counter, text and `--json`, error paths; fail: `pm status` (P2). Security: see "Security", 7 bugs. |
| 4. Regression | pass | Every earlier tests/qa module in full on `3040580` (B: 9 board modules, C: cli9-12, S: security s12); the modules this QA touched re-run on `24d7bd5`: 8 modules, 888 tests, all OK, unchanged. Sprint 13 adds 438 tests in 3 modules. |
| 5. Bugs | pass | 11 tasks, supervisor-level, labels `qa` + `bug` (7 + `security`), steps / expected / actual / test or screenshot; see below. |
| 6. Report | pass | This file plus the three part reports; screenshots under `docs/qa/shots/sprint-13/`. |
| 7. This repo: board and CLI | pass | Real DB and the board on 8765 never used; temp `PM_DB`/`PM_HOME`/`HOME` everywhere, own servers on free ports; no model called. Section 7 now names the Sprint 13 modules and helpers. |

## Bugs filed

All supervisor-level, labels `qa` and `bug`, sprint "Sprint 14" (from `pm
task list --label qa --json`, those whose detail says "Found by QA of
Sprint 13"). Status as of this report.

| Slug | Priority | Labels | Filed by | Delivered task | Status now |
| --- | --- | --- | --- | --- | --- |
| `qa-bug-escaped-json-password-kept` | P1 | qa, bug, security | qa-s13-security | mask-gaps-s12 / qa-bug-password-forms-not-masked | backlog (mask-gaps-s13) |
| `qa-bug-url-password-hash-empty-user-ipv6` | P1 | qa, bug, security | qa-s13-security | mask-gaps-s12 / qa-bug-url-password-with-slash-or-at | backlog (mask-gaps-s13) |
| `qa-bug-sprint-picker-list-wont-scroll` | P1 | qa, bug | qa-s13-board | qa-bug-sprint-picker-not-grouped-by-milestone (cause in combobox.js, 2597623) | backlog (board-fixes-s13) |
| `qa-bug-phone-header-overflows-with-plugin-link` | P1 | qa, bug | qa-s13-board | board-leftovers-6 / leftovers-from-board-leftovers-5 item (1) | backlog (board-fixes-s13) |
| `qa-bug-quoted-password-cut-at-punctuation` | P2 | qa, bug, security | qa-s13-security | mask-gaps-s12 / qa-bug-password-forms-not-masked | backlog (mask-gaps-s13) |
| `qa-bug-password-name-suffix-and-flag-forms` | P2 | qa, bug, security | qa-s13-security | mask-gaps-s12 / qa-bug-password-forms-not-masked | backlog (mask-gaps-s13) |
| `qa-bug-control-chars-split-key` | P2 | qa, bug, security | qa-s13-security | mask-gaps-s12 / qa-bug-invisible-marks-split-key | backlog (mask-gaps-s13) |
| `qa-bug-whsec-base64-secret-partly-kept` | P2 | qa, bug, security | qa-s13-security | mask-gaps-s12 / qa-bug-provider-formats-whsec-gldt | backlog (mask-gaps-s13) |
| `qa-bug-aws-id-joined-in-identifier` | P2 | qa, bug, security | qa-s13-security | mask-gaps-s12 / project rename, lead session | backlog (mask-gaps-s13) |
| `qa-bug-status-counts-done-duplicates` | P2 | qa, bug | qa-s13-cli | reopened-duplicate-in-milestone-progress (cli-fixes-s12) | backlog (board-fixes-s13) |
| `qa-bug-no-milestone-group-name-uppercase` | P2 | qa, bug | qa-s13-board | qa-bug-sprint-picker-not-grouped-by-milestone | backlog (board-fixes-s13) |

11 bugs: 0 P0, 4 P1, 7 P2; 7 from security, 1 from CLI, 3 from board, 0
from this report. Each has an expected failure in its part's module
(`test_security_s13.py` 101 for the 7, `test_cli_sprint13.py` 1,
`test_board_s13.py` 3), so a fix turns it into an unexpected success.

## Triage items filed by QA

| # | From | Item | Now |
| --- | --- | --- | --- |
| 58 | qa-s13-cli | A closed sprint's burn-up counts a duplicate reopened after the close as completed at the close; that close's retro says it was not delivered (each module documents its rule: an observation) | accepted as `burnup-duplicate-reopened-after-close` (backlog, board-fixes-s13) |

`pm triage list --status all` holds no other item from a qa-s13-* task (#55,
#56, #57 and #59 are workers' leftovers). Sprint 12's QA items: #52, #53,
#54 became Sprint 13 tasks (rows 36, 32, 34), all pass.

## Not covered / caveats

- **Main moved**: the parts tested `3040580`; main is now `24d7bd5`
  (leftovers-s13, antigravity-support, request-planner-mode: Sprint 14
  work, 71 files including text_mask.py, request_cli.py, inbox_feed.py,
  transcripts.py, combobox.js, search-row-fit.js, feed-rows.js). This report
  re-ran only the seven modules this QA touched plus `test_board_s12.py`
  on `24d7bd5`; the earlier modules (cli9/10, board core/s10/s11, pages,
  pages_s10/s11, security_s11) were not re-run on it. The new Sprint 14
  features themselves (goal requests, Antigravity, the bulk Sprint menu,
  the search row's new rules) are for Sprint 14's QA.
- **The security part's question to the PM** (comment on qa-s13-security,
  not filed): the documented exemptions of the assignment rule (a value
  starting with `/`, `.` or `~`, read as a path; one holding a single `.`
  between letters, read as a dotted name; starting with `%` or `{`, a
  template; an example word inside) also keep some generated passwords
  (e.g. base64 starting with `/`, `a7SaoH.Q7ZF...`). Masking them would
  over-mask paths and names, so the part left them as limits; the PM may
  decide otherwise.
- **Counting rows 13 and 15**: leftovers-from-board-leftovers-5 item (1)
  asked for `board.navLink` "through the header's width rules"; at 390 px
  in a project without Triage items the link makes the header overflow.
  The board part filed it P1 (not P0) and gave no verdict on the task; this
  report counts the item, and so the task and its parent board-leftovers-6,
  as a fail, as docs/qa/sprint-12.md did for tablet-header-leftovers. With
  Triage items present (the seed's demo, and Sprint 12's checks) the link
  hides and the header fits. If the PM reads the P1 as next to the done
  definition, both rows pass (36 of 36).
- **Rows passing with bugs next to them**: 1 (picker scroll is older than
  the grouping), 10, 16-18, 20 (new variants outside the fixed forms, by
  S's reading: "every delivered task's done definition holds"), 36 (`pm
  status` is a lane view not named in README's one rule).
- **Not re-run this sprint**: leftovers-from-board-leftovers-5 items (3)
  and (6) rest on Sprint 12 QA's board-core checks on `2f4b40a` and on
  `test_board_s12.py`.
- **Headless stand-ins** (B): phone taps are CDP touch events, the wheel a
  CDP mouseWheel; touch scrolling of the picker list was not driven; on a
  page wider than the phone, CDP taps can land off target, so the picker
  sweep opened the sheet's and New task's fields at 390 by focus.
- **Security limits**: no board/HTTP work this sprint; `requests.session_id`
  and NUL in process only; 54 + 39 skipped tests are documented limits.
- **Load**: the parts ran together on one machine (three QA workers); no
  Chrome timeout or BrokenPipe was seen in the runs reported.
  test_cli_sprint13 took 324 s alongside `pm test`, 104 s alone.

## pm test on this branch

`pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s13-report`
(`24d7bd5` + squad/qa + this report): **PASS** (compile, changelog, logo,
tests, smoke), 191.4 s.
