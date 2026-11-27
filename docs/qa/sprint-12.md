# QA report: Sprint 12

**Sprint 12: "Linear-style reporting: sprint updates, insights,
milestones"**: 43 tasks delivered (`pm sprint show "Sprint 12" --json`,
`counts.done` = 43, `retro.done`; closed 2026-11-27, "Sprint closed: 43
done.").

QA parent task `qa-sprint-12`, in six parts. The detailed per-part reports
are kept as written:

| Part | Task | Report | Main tested | Tests |
| --- | --- | --- | --- | --- |
| QA helpers send the write token | `qa-s12-token-helpers` | [sprint-12/helpers.md](sprint-12/helpers.md) | `b5df9d6` (first run), `2f4b40a` (final) | the 11 earlier modules (510 tests), helpers in `board_qa.py`, `board_pages_qa.py`, `test_cli_sprint9.py`, `s11_secrets_lib.py`; `scripts/qa/run_modules.py` (new) |
| Write token and masking rules, adversarial | `qa-s12-security` | [sprint-12/security.md](sprint-12/security.md) | `2f4b40a` | `tests/qa/test_security_s12.py` (313, new), `test_security_s11.py` (150) |
| CLI and backend | `qa-s12-cli` | [sprint-12/cli.md](sprint-12/cli.md) | `2f4b40a` | `tests/qa/test_cli_sprint12.py` (41, new), `test_cli_sprint9/10/11.py` (61, 46, 35) |
| Board core in Chrome | `qa-s12-board-core` | [sprint-12/board-core.md](sprint-12/board-core.md) | `2f4b40a` | `tests/qa/test_board_s12.py` (32, new), `test_board_core.py` (29), `test_board_s10.py` (37), `test_board_s11.py` (27), `test_board_scroll_bottom.py` (5); product `tests/test_board_peek.py` with `PM_BROWSER_TESTS=1` (33) |
| Board pages | `qa-s12-board-pages` | [sprint-12/board-pages.md](sprint-12/board-pages.md) | `2f4b40a` | `tests/qa/test_board_pages_s12.py` (29, new), `test_board_pages.py` (57), `test_board_pages_s10.py` (31), `test_board_pages_s11.py` (32) |
| This report | `qa-s12-report` | this file | `2f4b40a` (current main) | no re-run needed, see "Re-test on current main" |

**Main tested**: `2f4b40a` (Merge pm/board-leftovers-6) in every part
(qa-s12-token-helpers also ran first on `b5df9d6`, the main of when it
started). **Current main: `2f4b40a`** (`git -C <worktree> rev-parse --short
main`, at the time of this report): main has not moved since the parts ran.
The report branch `pm/qa-s12-report` is `squad/qa` (`5e90b50`, all five
parts merged) with main merged in (already contained).

**scripts/check.sh (`pm test`)**:

- qa-s12-security worktree (`2f4b40a` + its files): PASS (compile,
  changelog, logo, tests, smoke).
- qa-s12-cli worktree: PASS, 113.8 s, 1953 tests OK (skipped=89); one FLAKY
  passed on retry, `test_mask_gaps.Performance.test_large_single_tokens`
  (url-safe, transcript; wall-clock ratio under load), triage #53.
- qa-s12-board-core worktree: PASS, 144 s (the same test flaky once,
  url-safe, task text; passed on retry).
- qa-s12-board-pages worktree: PASS, 127 s.
- qa-s12-token-helpers: helpers.md records the module runs, not a `pm test`
  time.
- This branch (`2f4b40a` + squad/qa + this report): PASS, 127.1 s.

**Full tests/qa results per module** (each module in full, alone,
`python3 scripts/qa/run_modules.py OUTDIR MODULE`, i.e. `python3 -m
unittest discover -s <worktree>/tests/qa -t <worktree> -p MODULE`):

| Module | Part | Main | First run | Final |
| --- | --- | --- | --- | --- |
| `test_cli_sprint9.py` | helpers | `b5df9d6` | 61 tests, FAILED 3 (403: no token) | 61 OK, 65 s (`2f4b40a`) |
| `test_cli_sprint9.py` | cli | `2f4b40a` | 61 OK, 68 s | unchanged |
| `test_cli_sprint10.py` | helpers | `b5df9d6` | 46, FAILED 8 (403) | 46 OK, 97 s |
| `test_cli_sprint10.py` | cli | `2f4b40a` | 46 OK, 114 s | unchanged |
| `test_cli_sprint11.py` | helpers | `b5df9d6` | 35 OK | 35 OK, 113 s |
| `test_cli_sprint11.py` | cli | `2f4b40a` | 35 OK, 125 s | unchanged |
| `test_cli_sprint12.py` (new) | cli | `2f4b40a` | 10 test-side failures (wrong expectations, fixed) | 41 OK (expected failures=4: the 4 cli bugs), 104 s alone |
| `test_board_core.py` | helpers / board-core | `b5df9d6` / `2f4b40a` | 29 OK | 29 OK, 140 s / 142 s |
| `test_board_s10.py` | helpers / board-core | `b5df9d6` / `2f4b40a` | 37, FAILED 3 (403) | 37 OK, 249 s / 253 s |
| `test_board_s11.py` | helpers / board-core | `b5df9d6` / `2f4b40a` | 27, FAILED 2 (403) | 27 OK, 444 s / 448 s |
| `test_board_scroll_bottom.py` | helpers / board-core | `b5df9d6` / `2f4b40a` | 5 OK | 5 OK, 32 s / 33 s |
| `test_board_s12.py` (new) | board-core | `2f4b40a` | one run lost Chrome halfway under heavy load (BrokenPipe on DevTools in 10 tests; counted as load) | 32 OK (expected failures=2: the 2 core bugs), 1788 s |
| `test_board_pages.py` | helpers / board-pages | `b5df9d6` / `2f4b40a` | 57, FAILED 1 (`test_path_safety`, an artefact of a checkout under `/tmp`) | 57 OK, 190 s / 820 s (under load) |
| `test_board_pages_s10.py` | helpers / board-pages | `b5df9d6` / `2f4b40a` | 31, FAILED 4 + 1 error (harness's own prefs write refused) | 31 OK, 156 s / 166 s |
| `test_board_pages_s11.py` | helpers / board-pages | `b5df9d6` / `2f4b40a` | 32, FAILED 5 + 1 unexpected success (`qa-bug-models-remove-confirm-order` fixed) | 32 OK, no expected failure left, 362 s / 385 s |
| `test_board_pages_s12.py` (new) | board-pages | `2f4b40a` | one test-side failure (two restart tests shared `CopyServer`'s dir, fixed) | 29 OK (expected failures=6: the 6 pages bugs, `known_bug(slug)`), 379 s |
| `test_security_s11.py` | helpers / security | `b5df9d6` / `2f4b40a` | 150, FAILED 3 (`World.api()` writes refused) | 150 OK, no expected failure, 280 s / 396 s |
| `test_security_s12.py` (new) | security | `2f4b40a` | - | 313 ran: 215 pass, 59 expected failures (7 bugs), 39 skipped (limits, not bugs), 0 failures, 18 s |

Every first-run failure in an earlier module came from the write token
(helpers not sending it) or, once, from where the checkout was (`/tmp`);
each change is commented in the test. No regression of an earlier sprint
was found. `run_modules.py`'s summary line counts "expected failures=N" as
failures too (its regex matches inside it); the logs' last lines are the
results above.

## Result

Per delivered task, combining the parts (a task tested in several parts
fails if any part fails it; a parent fails while a sub-task fails):
**40 pass** (34 product tasks, 6 QA tasks as "QA itself"), **3 fail**, 0
other, out of 43, on `2f4b40a` (= current main).

Sprint 11 bugs: **all fixed**. The one left open by docs/qa/sprint-11.md,
`qa-bug-models-remove-confirm-order`, is fixed (7235539, merged 2e6bb7b)
and re-tested by two parts: pass. The 18 masking bugs, re-tested in
sprint-11.md on 5fbc9c3, still pass on 2f4b40a (the security part, with
harder variants).

Bugs filed this sprint: **19**, all `qa` + `bug` (7 also `security`): 1 P0,
2 P1, 16 P2. All are still `backlog`; none was fixed after the parts ran,
so there was nothing to re-test, and this report filed no new bug.

## Delivered tasks

Source: H = helpers.md, S = security.md, C = cli.md, BC = board-core.md,
BP = board-pages.md. All results are on `2f4b40a`.

| # | Task | Source | Result | Bug / notes |
| --- | --- | --- | --- | --- |
| 1 | board-insights | BC, C, BP | pass | BC: charts equal `/api/insights` and `pm stats --sprint all`, 390/1024/1440 x both themes, empty and one-sprint states, keyboard and AX (G then N, one Tab stop per chart, Show table). C: API vs `pm stats --by X`, errors. Bugs next to it, P2, not in the done definition: `qa-bug-insights-one-plural-wording` (BC: "1 duplicates", "1 QA bugs"), `qa-bug-skip-link-on-pages-without-board` (BP, also /insights). |
| 2 | qa-sprint-11 | C, BC, BP, S, H | QA itself (Sprint 11 QA) | Parent of the Sprint 11 QA parts; result in docs/qa/sprint-11.md. |
| 3 | header-tablet-widths | BC | pass | 641/700/768/820/900/1023 x mouse/touch x light/dark x 6 pages (144 cases) with worst-case counts and long names: one row, no overflow, 44 px touch targets; long project name ends in an ellipsis; direction.md states the rule. |
| 4 | qa-s11-security | S, H | QA itself | `test_security_s11.py` re-run in full: 150 OK, no expected failure. |
| 5 | qa-s11-cli | C, H | QA itself | `test_cli_sprint11.py` (and 9, 10) re-run in full: OK. |
| 6 | qa-s11-board-core | BC, H | QA itself | `test_board_s11.py`, `test_board_s10.py`, `test_board_core.py` re-run in full: OK. |
| 7 | qa-s11-board-pages | BP, H | QA itself | `test_board_pages_s11.py` (32 OK, marker removed by H), `test_board_pages.py`, `_s10.py`: OK. |
| 8 | qa-s11-report | BC, BP, C, H | QA itself | docs/qa/sprint-11.md; its open bug re-tested (see "Re-test of qa-bug-models-remove-confirm-order"). |
| 9 | qa-bug-secret-in-branch-name | S | pass | s11 `test_branch_name`; s12 branch on update, on move, with U+2060: refused. Bypass with U+034F filed: `qa-bug-invisible-marks-split-key` (P2). |
| 10 | qa-bug-secret-in-commit-subject | S | pass | s11 `test_commit_subject`, `test_worker_commit`. |
| 11 | qa-bug-aws-secret-key-not-masked | S | pass | s11 tests; s12 dash names, `export`, JSON, id and secret 300+ chars apart, through the CLI. |
| 12 | qa-bug-url-credentials-not-masked | S | pass | s11 tests; s12 `%2F`, upper-case scheme, `#access_token=`, `;token=`, `X-Amz-Signature=`. `/` or `@` in the password filed: `qa-bug-url-password-with-slash-or-at` (P2). |
| 13 | mask-gaps-s11 | S | pass | Parent of rows 9-12, 20-28: all pass; s11 suite 150 OK. One bypass of the column classification filed: `qa-bug-squad-lead-session-unchecked` (P2). |
| 14 | qa-bug-doctor-fix-leaves-secrets-in-db-file | S | pass | s11 `DoctorSecrets.test_fix_leaves_no_bytes_in_the_db_file`; s12 `DoctorFixIdentifiers` (raw branch and notes keys found, never printed, gone from pm.db/-wal after `--fix`). |
| 15 | mask-gaps-s11-b | S, BP, H | pass | Parent of rows 14, 16, 31-34, 43: all pass. |
| 16 | agent-text-via-board-api | S, H | pass (as designed) | Every write needs the page token; Sprint 11's reproduction (curl with the right Origin) is refused with 403 (S T1-T30). Residual, documented in README > Security: a local client that fetches `/` gets the token and its writes are stored as the user's (events masked). Raised to the PM as a comment, not filed. H: what the QA helpers needed (see "The write token"). |
| 17 | sprint-milestones | BP, C | **fail** | C: milestone CLI and API (add/list/show/update/close/reopen/remove/move, sprint add/set `--milestone`, `pm sprint list` grouped, `pm status`), all pass. BP: Settings > Milestones vs the CLI, add/edit/close/reopen/move, the strip line and overdue badge at 390/1024/1440 x both pass; **the Sprint pickers group by status, not by milestone**: `qa-bug-sprint-picker-not-grouped-by-milestone` (P0, see note under "Bugs filed"). Also `qa-bug-settings-write-offline-says-failed-to-fet` (P2). Triage #52 (C), #54 (BP). |
| 18 | peek-follow-ups | BC | pass | Pinned peek (`I`, Esc, ArrowDown, card menu "Peek", in the shortcuts dialog), not on phone/touch, elapsed time ticks while open; the product's peek Chrome suite with `PM_BROWSER_TESTS=1`: 33 OK, none skipped. |
| 19 | qa-bug-inbox-sprint-change-wording | C | pass (fixed) | `InboxWordsLikeTheFeed.test_every_sprint_change_reads_the_same` (Node feed.js vs `/api/inbox`); test_cli_sprint11's test passes. |
| 20 | qa-bug-secret-in-sprint-name | S | pass | s11 `test_sprint_name`; s12 via task update, task add, full-width. U+034F bypass: `qa-bug-invisible-marks-split-key`. |
| 21 | qa-bug-secret-in-saved-view | S | pass | s11 tests; s12 nested and as a key, board API with the token. |
| 22 | qa-bug-secret-in-squad-scope | S | pass | s11 test; s12 `test_squad_scope_update`. |
| 23 | qa-bug-secret-in-model-fields | S | pass | s11 tests; s12 update path (4 fields), board API. |
| 24 | qa-bug-aws-id-in-slug-or-label | S | pass | s11 tests; s12 label after creation, list, task add, triage-derived slug, new project, board API. Bypass through `pm project rename` filed: `qa-bug-project-rename-skips-secret-check` (P2). |
| 25 | qa-bug-password-assignments-kept-in-task-text | S | pass | The forms it named are masked (`=`, `:`, export, TOML, YAML, JSON, CRLF, ...). Other common forms get past it: `qa-bug-password-forms-not-masked` (P1). |
| 26 | qa-bug-provider-key-formats-missing | S | pass | Stripe/GitLab and rk_live_, sk_test_, ghs_, gho_, sk-svcacct-, sk-ant-admin. whsec_/gldt-/glrt- filed: `qa-bug-provider-formats-whsec-gldt` (P2). |
| 27 | qa-bug-zero-width-split-key | S | pass | Every Cf invisible (U+200B/C/D, U+2060, BOM, soft hyphen, LRM, RLO, U+180E, tag space), full-width, `%XX`, JSON `\u`. Non-Cf marks filed: `qa-bug-invisible-marks-split-key` (P2). |
| 28 | qa-bug-pem-middle-lines-unmasked | S | pass | s11 `test_jl_split_mid`; s12 CRLF, indented, `\n`-escaped JSON, lower-case BEGIN, double space. |
| 29 | qa-bug-header-inbox-word-1280 | BC | pass (fixed) | `S11BugsRetest`: 1280/1366/1439/1440 mouse, 1440/1599/1600 touch x both themes: Triage, Inbox, Requests agree. |
| 30 | qa-fixes-s11-a | C, BC | pass | Parent of rows 19, 29: both pass. |
| 31 | qa-bug-secret-in-template-files | S | pass | s11 tests; s12 description with U+2060 masked on read. |
| 32 | qa-bug-secret-in-prefs | S | pass | s11 tests; s12 value through BOM, pref key. |
| 33 | qa-bug-overmask-wrapped-base64 | S | pass | s11 `OverMasking.test_b64_wrapped_76`; s12 `keep-base64-image-76`. New over-masking of timestamps/SHAs/UUIDs after secret names filed: `qa-bug-overmask-values-after-secret-names` (P2). |
| 34 | qa-bug-event-data-keys-not-masked | S | pass | s11 `test_model_option_name`; s12 update path. |
| 35 | qa-bug-squads-direct-load-no-inbox | C, BC | pass (fixed) | C: served page and modules; BC: /squads by URL at 390/1024/1440 x both has Inbox, Triage, Requests; the sweep's Squads rows pass. |
| 36 | board-leftovers-5 | C, BC, BP | **fail** | Parent of rows 35, 37-42; fails while row 40 fails (`qa-bug-search-row-wraps-with-long-label`). The other sub-tasks pass; C ran its product tests (test_board_leftovers_5/6, test_insights, test_sprint_updates): OK. |
| 37 | plugin-reserved-keys | C | pass | `/api/plugins` `reserved_keys`; `pm plugin doctor` `key_clash` for declared and module shortcut keys; bad keys refused at `pm plugin add`. |
| 38 | carried-over-reopened-duplicates | C, BC | pass | C: sprint.js `carriedOver()`/`countTasks()` in Node on real API data, burn-up scope = strip. BC: "3/18 done", "15 carried over", burn-up "3 of 18" at 1440/1024/390. |
| 39 | flaky-serve-stale-restart | C | pass | The test 10x in one process, 10x with a busy loop per CPU: all OK (and `TestStatusStale` the same). |
| 40 | tablet-header-leftovers | BC, C | **fail** | Items (1), (2), (4) pass, (5) n/a (not board-visible; `pm test` passes); C's non-UI checks pass. Item (3) passes with short labels but **with a long label (29 of 32 chars) the search row wraps** at 840-944 px mouse / 900-1022 px touch and Display is alone on a third line at 641-656 px touch: `qa-bug-search-row-wraps-with-long-label` (P2). BC's verdict "PASS except item (3) with a long label" counted as a fail here. |
| 41 | insights-milestones-leftovers | BC, BP, C | pass | (1) link widths, (3) range kept across reloads (server pref), (4) outlier arrow, (5) "Most rework" never the no-label group (BC); (7) Move up/down, add/remove sprint in Settings, (2) plugin pages (BP); (3) pref API, (5), (6), (7), (8) (C). |
| 42 | requests-count-stops-at-50 | C, BC | pass | BC: with 112 failed requests the header says 112, the panel 50 rows + "62 older requests not listed (62 need you)". C: `older` `{count, need_you}` adds up to the Inbox. Bug next to it: the panel's "pm request list shows them all." is not true (`pm request list` stops at 50): `qa-bug-request-list-stops-at-50` (P2). |
| 43 | qa-bug-models-remove-confirm-order | H, BP | pass (fixed) | See "Re-test of qa-bug-models-remove-confirm-order". Escape on the row filed: `qa-bug-model-remove-confirm-no-escape` (P2). |

Tally: **40 pass** (34 product tasks, 6 QA tasks as "QA itself"), **3
fail** (rows 17, 36, 40), 0 other. Every fail row names a bug that exists
and is labelled `qa` + `bug` (`qa-bug-sprint-picker-not-grouped-by-milestone`,
`qa-bug-search-row-wraps-with-long-label`).

Also checked, not Sprint 12 tasks: **board-leftovers-6** (Sprint 13, merged
as `2f4b40a`, so on the main tested): C and BP pass its items, with bugs
`qa-bug-request-close-no-feed-row`, `qa-bug-inbox-close-says-pm-replied`,
`qa-bug-readme-milestones-reorder` (C, P2), `qa-bug-phone-lane-tabs-missing-after-page`
(BP, P1), `qa-bug-skip-link-on-pages-without-board` (BP, P2); S found its
new write route refused without the token. **Sprint updates on the strip**
(sprint-updates, an earlier sprint, re-checked as asked): C pass (caveat:
`pm sprint show` shows the latest only, `pm sprint updates` lists them
all), BP pass with `qa-bug-sprint-update-popover-stays-open-after-ta` (P2).

### Tasks no part covered

None: every delivered task has at least one part (Source column). The six
QA tasks (rows 2, 4-8) are QA itself: their deliverables are the Sprint 11
report and modules, which the parts re-ran in full on `2f4b40a`, all OK.
Parents (rows 13, 15, 30, 36) are judged by their children's rows.

### Re-test of qa-bug-models-remove-confirm-order

The bug docs/qa/sprint-11.md left open (P2, Settings > Models: the Remove
confirm put the confirming Remove before Keep). Fixed in `7235539`
(mask-gaps-s11-b, merged `2e6bb7b`); the task is done.

- **H** (on `b5df9d6`, again on `2f4b40a`):
  `test_board_pages_s11.py::SettingsDialogs::test_model_remove_confirm_keep_then_remove`
  was an unexpected success; its `expectedFailure` was removed, the comment
  names the bug and the fix commit. 32 of 32 OK.
- **BP** (on `2f4b40a`): **fixed** at 390, 1024 and 1440 in light and dark,
  for a model without a key (local-llama) and one with a key (gpt-qa): the
  row reads **Keep, then Remove** in the DOM and on screen (Remove the only
  danger button), focus on Keep, Keep closes the row with focus back on the
  row's Remove and removes nothing; the question is "Remove local-llama?" or
  "Remove gpt-qa? Its saved key is deleted too."; Remove on a model with a
  key removes it (DELETE 200), focus on Add a model. Test:
  `test_board_pages_s12.py::ModelsRemoveConfirm::test_keep_then_remove_every_width_and_theme`
  (shots `model-remove-nokey-1440-light.png`, `model-remove-key-390-dark.png`).
  Found next to it: Escape on that row does nothing,
  `qa-bug-model-remove-confirm-no-escape` (P2,
  `ModelsRemoveConfirm::test_escape_keeps_the_model`).

No `expectedFailure` is left in the Sprint 9-11 modules on `2f4b40a`.

### Re-test on current main

Current main is `2f4b40a`, the main every part tested; it has not moved, so
there was nothing to merge (`git merge main`: "Already up to date"). None
of the 19 bugs this QA filed is `done` (all `backlog`, `pm task list
--label qa --json`), so no targeted re-test was due and no marker was
removed. No new bug was filed.

## The write token

**What changed on main** (H): since mask-gaps-s11-b (`7235539`, merged
`2e6bb7b`) every board API write (any method but GET under `/api/`, plugin
routes included) needs the page token in `X-PM-Token`, else 403 with
`X-PM-Token-Refused` (`pmtool/server.py` `_check_token`). The token is new
each time a server starts and is handed out only in the board page
(`<meta name="pm-write-token">`); in-process servers expose
`srv.write_token`. The page's `api.js` sends it and, on a refused write,
fetches the page again and retries once.

**What the QA helpers needed** (tests/qa and scripts/qa only):

| Helper | Change |
| --- | --- |
| `scripts/qa/board_qa.py` `Board.api()` | writes send `srv.write_token`; `token=False` omits it |
| `scripts/qa/board_pages_qa.py` `Harness.api()` | the same (fixes the harness's own `PUT /api/prefs` resets) |
| `tests/qa/test_cli_sprint9.py` `ServerMixin.http()` (shared by sprint10/11) | `page_token()` reads the meta tag from our own `pm serve --port 0`, afresh per write |
| `scripts/qa/s11_secrets_lib.py` `World.api()` | the same as `ServerMixin` |
| `test_board_pages_s11.py::AutoRefreshRetest::test_reload_note_inside_every_modal` | the browser's log of a 403 after the test restarts the server is by design (api.js retries); each step now also asserts a write after the restart succeeds |
| `scripts/qa/run_modules.py` (new), `tests/qa/README.md` | module runner; the token note |

Every other write in tests/qa and scripts/qa goes through these four
helpers (H searched `fetch(`, `urlopen`, `Request(`, `HTTPConnection`,
`.request(` and the method names; the in-page `fetch()` calls are GETs).

**What was seen vs the brief.** The brief expected 19 failures and 2
unexpected successes, including "two security tests expecting
secret-looking names to be accepted". H saw, on `b5df9d6` with the test
code as on main: **29 failures, 1 error and 1 unexpected success** (cli9 3,
cli10 8, pages 1, s10 3, pages_s10 4 + 1 error, s11 2, pages_s11 5 + the
unexpected success, security_s11 3). 28 failures and the error were the
token; `test_board_pages.py::TestAgentTranscripts::test_path_safety` was an
artefact of running from a clone under `/tmp` (passes from the worktree);
the unexpected success was `qa-bug-models-remove-confirm-order`, fixed.
**No such security tests were found**: no `test_security_s11.py` test
failed for a refused name; once the token is sent all 150 pass
(`Inventory.test_planting_commands_succeeded` already accepts the refusal
since mask-gaps-s11). Nothing was changed for that item; the brief's
counts may come from another main. Same final results on `b5df9d6` and
`2f4b40a`: 510 of 510.

The board parts checked the page's own writes with a `fetch` wrapper and
Chrome's error log: BC (drag, quick edit and undo, bulk, comment, Ask box,
New task, save view, Insights pref) and BP (every Settings write: models,
key, milestones, prefs, plugins, project, secret check, sprint updates):
all 2xx, no 403; after a server restart with the page open the next write
is refused once and retried with the new token (201/200, stored).

## Security

From security.md (on `2f4b40a`).

**What was attacked.**

- **The write token** (T1-T30, `pm serve --port 0` with a raw-socket
  client; "refused" = 403 with `X-PM-Token-Refused` and every cell of every
  table unchanged): no token / no Origin / wrong token on all 63 write routes
  (plugin routes at every depth, `secret-check`, milestone move); token
  variants (empty, truncated, extended, swapcase, quoted, `Bearer`, doubled,
  non-ASCII); header name variants; duplicate headers (first wins); the
  token in query, cookie or JSON body; PATCH/OPTIONS (CORS preflight from
  evil.example)/TRACE/CONNECT/PROPFIND/HEAD; method overrides; cross-site
  simple requests (text/plain, form, multipart, Origin evil/`null`/none);
  Origin tricks with the right token; Host / DNS rebinding tricks; keep-alive
  (token per request); chunked body; plugin routes; refusal echo; token
  shape (43 url-safe chars, 256 bits, per server and per restart, stale and
  other-server tokens refused); `secrets.compare_digest`; the token in any
  GET body or header, JSONP, static files, page headers (once in the
  `<meta>`, CSP `frame-ancestors 'none'`, nosniff, no-store, no ACAO), the
  server log, DB bytes, files under PM_HOME/HOME, `pm log`, `pm serve
  --ensure/--status`; GET routes with write-looking params write nothing;
  identifiers through the board API with the token (refused).
- **The masking rules** (in-process `text_mask.mask_text` and
  `transcript_mask.mask`, then through an agent's `pm task add --detail`):
  password assignment forms, key names, invisible characters, encodings and
  look-alikes, URL credentials, AWS forms, provider formats, PEM fragments,
  and over-masking samples.
- **The identifier refusal** (an agent's `pm`, PM_AGENT set, no TTY):
  branch, labels, slug, sprint name, squad scope and lead session, model
  fields, view definition, project base/name/rename, prefs keys/values,
  triage-derived slugs, milestones, templates.

**Where each key or token was searched**: CLI output (text and `--json`),
every API route, the server access log, the DB rows and raw `pm.db`/`-wal`
bytes, every file under the temp PM_HOME and HOME, events (`pm log
--json`); fake keys built at run time from fragments
(`s11_secrets_lib.make`).

**Token: no bypass.** Every write without the right token was refused and
wrote nothing; the lower-case header name is accepted only with the right
token (HTTP names are case-insensitive). The one residual is by design and
documented (README > Security): a local program that fetches `/` gets the
token, and its writes are stored as the user's (events masked); raised to
the PM as a comment. Not attacked: browsers' own preflight / Origin
behaviour (inferred from the server's answers, not driven in Chrome).

**Masking bugs** (none breaks a delivered sub-task's own steps, so none P0;
none against the token):

| Bug | P | What gets past |
| --- | --- | --- |
| `qa-bug-password-forms-not-masked` | P1 | `--password=`, `--password X`, `DB_PASS=`, `<password>`, `=>`, `:=`, backticks, aligned spaces; passphrase, signing_key, encryption_key, master_key, private-key names (task text; transcripts miss several too) |
| `qa-bug-invisible-marks-split-key` | P2 | U+034F, variation selectors, Hangul fillers, combining marks inside a key: both maskers and the identifier refusal (branch, sprint name) |
| `qa-bug-url-password-with-slash-or-at` | P2 | an unencoded `/` (kept whole) or `@` (kept in part) in a URL password |
| `qa-bug-provider-formats-whsec-gldt` | P2 | Stripe `whsec_`, GitLab `gldt-`/`glrt-` |
| `qa-bug-overmask-values-after-secret-names` | P2 | over-masking: ISO timestamps, short SHAs, UUIDs after a token/secret name masked for good; a sprint name with one refused |
| `qa-bug-project-rename-skips-secret-check` | P2 | `pm project rename` accepts a lowercased AWS key id |
| `qa-bug-squad-lead-session-unchecked` | P2 | `squads.lead_session` stores any string from `pm squad update --lead-session` |

`test_security_s12.py`: 59 expected failures, one per (case, path) of these
bugs; `scripts/qa/s12_security_strict.py` (`QA_S12_STRICT=1`) runs them as
plain tests and the failures are exactly those 59. 39 skipped tests are
documented limits, not bugs (visible blanks splitting a key, HTML-escaped
and upper-case-prefix variants, a key wrapped over lines or writes, 40
base64 chars without context, single PEM lines, glpat- with 19 chars, bare
`auth=`/`pin=`, YAML next-line values, `-pVALUE`, `user:pass@host` without a
scheme; validation errors that repeat the caller's own refused input on
stderr, nothing stored).

## Checklist sections (docs/qa/checklist.md)

| Section | Result | Notes |
| --- | --- | --- |
| 1. Delivered tasks | fail (3 of 43) | All 43 have a row above, checked on `2f4b40a` (main, at and after every merge); every fail names a `qa` + `bug` task. |
| 2. Tests | pass | `pm test` PASS in the security, CLI, board-core and board-pages worktrees (one known flaky, triage #53) and on this branch. |
| 3. Use the product | fail (bugs filed) | Browser: BC 144 tablet header cases, Insights 390/1024/1440 x both, sweep 180 of 180 rows; BP 102 of 102 page/state rows, milestones, sprint updates, plugin pages, Settings button order and writes. Fails: picker grouping (P0), phone lane tabs after a page (P1), search row with a long label, plural wording, skip link, popover Tab-out, model confirm Escape, offline wording (P2). CLI: every Sprint 12 backend task, text and `--json`, error paths (C, 41 tests). Security: see "Security". Accessibility: Tab order, Escape, AX tree (no unnamed node), contrast in both themes: pass except the three a11y P2s. |
| 4. Regression | pass | All 11 earlier tests/qa modules in full on `2f4b40a` (H, and again by C, BC, BP, S): 510 of 510 OK after the token changes; no regression. Sprint 12 adds 415 tests in 4 modules. |
| 5. Bugs | pass | 19 tasks, supervisor-level, labels `qa` + `bug` (7 + `security`), steps / expected / actual / test or screenshot; see below. |
| 6. Report | pass | This file plus the five part reports; screenshots under `docs/qa/shots/sprint-12/` (`core/`, `pages/`). |
| 7. This repo: board and CLI | pass (caveat) | Real DB and the board on 8765 never used; temp `PM_DB`/`PM_HOME` everywhere, temp HOME for CLI and security runs; **Chrome ran under the real HOME** (see caveats); no model called. Section 7 now names the Sprint 12 modules, the write token (QA helpers must send `X-PM-Token`; how each helper gets it) and `scripts/qa/run_modules.py`. |

## Bugs filed

All supervisor-level, labels `qa` and `bug`, sprint "Sprint 13" (from `pm
task list --label qa --json`, those whose detail says "Found by QA of
Sprint 12"). Status as of this report on `2f4b40a`.

| Slug | Priority | Labels | Filed by | Delivered task | Status now |
| --- | --- | --- | --- | --- | --- |
| `qa-bug-sprint-picker-not-grouped-by-milestone` | P0 | qa, bug | qa-s12-board-pages | sprint-milestones | backlog |
| `qa-bug-password-forms-not-masked` | P1 | qa, bug, security | qa-s12-security | mask-gaps-s11 / qa-bug-password-assignments-kept-in-task-text | backlog |
| `qa-bug-phone-lane-tabs-missing-after-page` | P1 | qa, bug | qa-s12-board-pages | board-leftovers-6 (Sprint 13) and the other non-board pages | backlog |
| `qa-bug-invisible-marks-split-key` | P2 | qa, bug, security | qa-s12-security | mask-gaps-s11 / qa-bug-zero-width-split-key | backlog |
| `qa-bug-url-password-with-slash-or-at` | P2 | qa, bug, security | qa-s12-security | mask-gaps-s11 / qa-bug-url-credentials-not-masked | backlog |
| `qa-bug-provider-formats-whsec-gldt` | P2 | qa, bug, security | qa-s12-security | mask-gaps-s11 / qa-bug-provider-key-formats-missing | backlog |
| `qa-bug-overmask-values-after-secret-names` | P2 | qa, bug, security | qa-s12-security | mask-gaps-s11 (over-masking) | backlog |
| `qa-bug-project-rename-skips-secret-check` | P2 | qa, bug, security | qa-s12-security | mask-gaps-s11 / qa-bug-aws-id-in-slug-or-label | backlog |
| `qa-bug-squad-lead-session-unchecked` | P2 | qa, bug, security | qa-s12-security | mask-gaps-s11 (column classification) | backlog |
| `qa-bug-request-list-stops-at-50` | P2 | qa, bug | qa-s12-cli | requests-count-stops-at-50 | backlog |
| `qa-bug-request-close-no-feed-row` | P2 | qa, bug | qa-s12-cli | board-leftovers-6 (Sprint 13) | backlog |
| `qa-bug-inbox-close-says-pm-replied` | P2 | qa, bug | qa-s12-cli | board-leftovers-6 (Sprint 13) | backlog |
| `qa-bug-readme-milestones-reorder` | P2 | qa, bug | qa-s12-cli | board-leftovers-6 (Sprint 13) | backlog |
| `qa-bug-search-row-wraps-with-long-label` | P2 | qa, bug | qa-s12-board-core | tablet-header-leftovers (item 3) | backlog |
| `qa-bug-insights-one-plural-wording` | P2 | qa, bug | qa-s12-board-core | board-insights | backlog |
| `qa-bug-model-remove-confirm-no-escape` | P2 | qa, bug | qa-s12-board-pages | qa-bug-models-remove-confirm-order | backlog |
| `qa-bug-settings-write-offline-says-failed-to-fet` | P2 | qa, bug | qa-s12-board-pages | sprint-milestones (Settings > Milestones) | backlog |
| `qa-bug-skip-link-on-pages-without-board` | P2 | qa, bug | qa-s12-board-pages | board-leftovers-6 (Sprint 13), board-insights | backlog |
| `qa-bug-sprint-update-popover-stays-open-after-ta` | P2 | qa, bug | qa-s12-board-pages | sprint updates on the strip (earlier sprint) | backlog |

19 bugs: 1 P0, 2 P1, 16 P2; 7 from security, 4 from CLI, 2 from board
core, 6 from board pages, 0 from the helpers and 0 from this report. Each
has an expected failure in its part's module (`known_bug(slug)` in
`test_board_pages_s12.py`), so the fix turns it into an unexpected
success. Two slugs are cut at 48 characters by `pm task add`.

**Note on `qa-bug-sprint-picker-not-grouped-by-milestone` (P0).** Filed P0
by the checklist's rule because sprint-milestones' done definition says
"the sprint picker groups by milestone", and the header's, the detail
sheet's and New task's Sprint pickers group by status (Active, Planned,
Closed) with the milestone as a second line ("Milestone: Pages beta";
typing a milestone name finds its sprints). README and
changes/sprint-milestones.md describe that second line, so it may be a
deliberate design: **the supervisor may lower or close it if that design
is accepted**; row 17 (sprint-milestones) would then pass.

## Triage items filed by QA

| # | From | Item | Now |
| --- | --- | --- | --- |
| 52 | qa-s12-cli | Milestone progress and `pm stats` (and Insights) leave a reopened duplicate out; the sprint strip and the burn-up count it (each module documents its own rule: an observation) | new |
| 53 | qa-s12-cli | Flaky test: `test_mask_gaps.Performance.test_large_single_tokens` (url-safe, transcript), a wall-clock ratio that failed under load in `pm test` (board-core saw it too, task text) | new |
| 54 | qa-s12-board-pages | Settings > Milestones: a reopened milestone shows among the closed rows for about a second, then jumps to its place | new |

`pm triage list --json` holds no other item from a qa-s12-* task (#51 is
board-leftovers-6's own leftovers). Sprint 11's #50 (two feed rows for `pm
request close`) became board-leftovers-6's sub-task
activity-feed-pm-request-close-on-a-waiting-requ (done); C's two close bugs
are what is left of it.

## Not covered / caveats

From the part reports and this one:

- **Chrome under the real HOME**: `PM_DB` and `PM_HOME` were temp
  everywhere, but under a temp HOME headless Chrome on this Mac never
  answers `Page.navigate`, so the board parts (and the product's peek suite,
  `--keep-home`) ran Chrome with the real HOME. Servers used temp DBs; the
  real DB was never opened. CLI and security runs used a temp HOME.
- **No real CORS preflight in a browser**: the token attacks drove the
  server with a raw-socket client; the browser's own preflight and Origin
  behaviour is inferred from the server's answers. The page's token refresh
  after a restart was driven in Chrome (BP; BC's writes).
- **Token residual by design**: a local program can fetch `/` and get the
  token; its writes are the user's. Documented, raised as a comment, not
  filed.
- **Touch drag** can't be driven headless (a scroll); the drag write was
  checked with the mouse. Touch at tablet widths was not repeated for the
  Settings pages (BC covered the header there).
- **Writes not driven**: saved views' Update view, rename and delete in the
  token check (BC); the plugin's keys (Y, G then Y, native `alert`) and the
  "Page not available" note (BP).
- **Load**: one full `test_board_s12.py` run lost Chrome (BrokenPipe on
  DevTools) while other QA suites and C's busy loops ran; counted as load,
  the full run passed afterwards. Worth watching.
- **Headless stand-ins**: the sprint update popover's Tab-out and the
  browser UI's Tab stop are headless Chrome's; the hung-server case is a
  stand-in process, not a real stuck `pm serve`. Reduced motion was always
  on in the board harness.
- **Masking limits** (39 skipped tests, listed under "Security") are
  accepted limits, not re-argued here.
- **Counting**: row 40 (tablet-header-leftovers) and its parent row 36 are
  fails by this report's reading of BC's "PASS except item (3) with a long
  label" (the bug is P2; with short labels the item passes). Rows 1, 9,
  12, 13, 20, 24-27, 33, 42 and 43 pass though bugs were filed next to
  them: each sub-task's own steps pass and the bugs are new variants or
  outside the done definitions, by the parts' readings (S: "none breaks a
  delivered done definition"). Closest call: mask-gaps-s11 (row 13)
  says "ordinary text is still not over-masked (the real-task-text sample
  test still passes unchanged)"; that sample test passes, while
  `qa-bug-overmask-values-after-secret-names` shows timestamps, SHAs and
  UUIDs after a secret name masked; S counted the row as pass. Row 17 hinges on the P0's
  design question above.
- **sprint-updates** (an earlier sprint's task): the old done definition
  says "pm sprint show lists them"; `pm sprint show` shows the latest only
  and `pm sprint updates` lists them all (C, caveat, not filed).
- **H's first run** on `b5df9d6`; the brief's 19 failures / 2 unexpected
  successes / two security tests were not reproduced (see "The write
  token").

## pm test on this branch

`pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s12-report`
(`2f4b40a` + squad/qa + this report): **PASS** (compile, changelog, logo,
tests, smoke), 127.1 s.
